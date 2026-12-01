"""Unit tests for price parsing, HTML extraction, mock:// URLs, and SSRF protection."""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from app.scraper import (
    InvalidURLError,
    PriceParseError,
    ScrapedPrice,
    ScraperError,
    extract_price_from_html,
    fetch_price,
    parse_price,
    validate_product_url,
)


class TestParsePrice:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1 299,99 zł", Decimal("1299.99")),
            ("1\u00a0299,99\u00a0zł", Decimal("1299.99")),
            ("2499.00 PLN", Decimal("2499.00")),
            ("€ 89,50", Decimal("89.50")),
            ("1.299,00 zł", Decimal("1299.00")),
            ("$1,299.99", Decimal("1299.99")),
            ("1 299,- zł", Decimal("1299.00")),
            ("1299", Decimal("1299.00")),
            ("0,99 PLN", Decimal("0.99")),
            ("12 345,67 zł", Decimal("12345.67")),
            ("2.499 zł", Decimal("2499.00")),
        ],
    )
    def test_valid_polish_and_international_formats(self, raw: str, expected: Decimal) -> None:
        assert parse_price(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "   ",
            "brak ceny",
            "-199,00 zł",
            "0,00 zł",
            "0.00",
        ],
    )
    def test_invalid_prices_raise(self, raw: str) -> None:
        with pytest.raises(PriceParseError):
            parse_price(raw)


class TestValidateProductUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.x-kom.pl/p/12345-sluchawki.html",
            "http://example.com/product/1",
            "https://8.8.8.8/product",
            "mock://product/1499.00",
            "mock://x-kom/sony-wh-1000xm5/1249.00?vary=true",
        ],
    )
    def test_allows_safe_public_and_mock_urls(self, url: str) -> None:
        assert validate_product_url(url) == url

    @pytest.mark.parametrize(
        "unsafe_url",
        [
            "",
            "   ",
            "file:///etc/passwd",
            "ftp://example.com/price.txt",
            "javascript:alert(1)",
            "gopher://example.com:70/1",
            "http://localhost/admin",
            "http://localhost:8000/api/health",
            "http://127.0.0.1/secret",
            "http://127.0.0.1:8000/",
            "http://[::1]/",
            "http://0.0.0.0/",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/internal",
            "http://172.16.0.5/internal",
            "http://192.168.1.1/router",
            "http://db:5432/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://service.local/api",
            "http://2130706433/",
            "http://0x7f000001/",
            "http://0177.0.0.1/",
            "http://user:pass@example.com/product",
            "mock://",
        ],
    )
    def test_blocks_ssrf_and_unsafe_urls(self, unsafe_url: str) -> None:
        with pytest.raises(InvalidURLError):
            validate_product_url(unsafe_url)


class TestExtractPriceFromHtml:
    def test_custom_css_selector_priority(self) -> None:
        html = """
        <html>
          <head>
            <meta property="product:price:amount" content="999.00" />
          </head>
          <body>
            <span class="custom-promo-price">1 149,50 zł</span>
          </body>
        </html>
        """
        result = extract_price_from_html(html, css_selector=".custom-promo-price")
        assert result == ScrapedPrice(
            price=Decimal("1149.50"), currency="PLN", in_stock=True
        )

    def test_json_ld_product_offer(self) -> None:
        html = """
        <html>
          <head>
            <script type="application/ld+json">
            {
              "@context": "https://schema.org",
              "@type": "Product",
              "name": "Sony WH-1000XM5",
              "offers": {
                "@type": "Offer",
                "price": "1249.99",
                "priceCurrency": "PLN",
                "availability": "https://schema.org/InStock"
              }
            }
            </script>
          </head>
          <body></body>
        </html>
        """
        result = extract_price_from_html(html)
        assert result == ScrapedPrice(
            price=Decimal("1249.99"), currency="PLN", in_stock=True
        )

    def test_json_ld_out_of_stock(self) -> None:
        html = """
        <html><head>
          <script type="application/ld+json">
          {
            "@graph": [
              {
                "@type": "Product",
                "offers": {
                  "@type": "Offer",
                  "price": "89,50",
                  "priceCurrency": "EUR",
                  "availability": "https://schema.org/OutOfStock"
                }
              }
            ]
          }
          </script>
        </head></html>
        """
        result = extract_price_from_html(html)
        assert result == ScrapedPrice(
            price=Decimal("89.50"), currency="EUR", in_stock=False
        )

    def test_meta_tag_extraction(self) -> None:
        html = """
        <html>
          <head>
            <meta property="product:price:amount" content="2499.00" />
            <meta property="product:price:currency" content="PLN" />
          </head>
          <body><p>Product page</p></body>
        </html>
        """
        result = extract_price_from_html(html)
        assert result == ScrapedPrice(
            price=Decimal("2499.00"), currency="PLN", in_stock=True
        )

    def test_microdata_itemprop_extraction(self) -> None:
        html = """
        <html><body>
          <div itemscope itemtype="https://schema.org/Offer">
            <span itemprop="price" content="359.00">359,00 zł</span>
            <meta itemprop="priceCurrency" content="PLN" />
            <link itemprop="availability" href="https://schema.org/InStock" />
          </div>
        </body></html>
        """
        result = extract_price_from_html(html)
        assert result == ScrapedPrice(
            price=Decimal("359.00"), currency="PLN", in_stock=True
        )

    def test_common_selector_fallback(self) -> None:
        html = """
        <html><body>
          <div class="product-price">€ 199,90</div>
        </body></html>
        """
        result = extract_price_from_html(html)
        assert result == ScrapedPrice(
            price=Decimal("199.90"), currency="EUR", in_stock=True
        )

    def test_missing_price_raises(self) -> None:
        with pytest.raises(PriceParseError):
            extract_price_from_html("<html><body><p>Brak informacji</p></body></html>")


class TestFetchPrice:
    def test_mock_url_deterministic(self) -> None:
        result = fetch_price("mock://product/1499.00")
        assert result == ScrapedPrice(
            price=Decimal("1499.00"), currency="PLN", in_stock=True
        )

    def test_mock_url_with_currency_and_stock(self) -> None:
        result = fetch_price("mock://shop/item/299.50?currency=EUR&in_stock=false")
        assert result == ScrapedPrice(
            price=Decimal("299.50"), currency="EUR", in_stock=False
        )

    def test_mock_url_with_variation_stays_within_jitter(self) -> None:
        result = fetch_price("mock://x-kom/gpu/1000.00?jitter=0.05")
        assert Decimal("950.00") <= result.price <= Decimal("1050.00")
        assert result.currency == "PLN"

    def test_fetch_price_blocks_ssrf_before_network(self) -> None:
        with pytest.raises(InvalidURLError):
            fetch_price("http://127.0.0.1:8000/api/health")

    def test_fetch_price_http_mocked_transport(self, monkeypatch: pytest.MonkeyPatch) -> None:
        html = '<html><body><span class="sale-price">499,99 zł</span></body></html>'
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, text=html, request=request)
        )
        real_client_cls = httpx.Client

        def _client_factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client_cls(*args, **kwargs)

        monkeypatch.setattr("app.scraper._verify_dns_not_private", lambda host, port: None)
        monkeypatch.setattr("app.scraper.httpx.Client", _client_factory)

        result = fetch_price("https://shop.example.com/item-1")
        assert result == ScrapedPrice(
            price=Decimal("499.99"), currency="PLN", in_stock=True
        )

    def test_fetch_price_blocks_ssrf_redirect(self, monkeypatch: pytest.MonkeyPatch) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                request=request,
            )
        )
        real_client_cls = httpx.Client

        def _client_factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client_cls(*args, **kwargs)

        monkeypatch.setattr("app.scraper._verify_dns_not_private", lambda host, port: None)
        monkeypatch.setattr("app.scraper.httpx.Client", _client_factory)

        with pytest.raises(InvalidURLError):
            fetch_price("https://shop.example.com/redirect")

    def test_fetch_price_wraps_http_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(503, text="Unavailable", request=request)
        )
        real_client_cls = httpx.Client

        def _client_factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client_cls(*args, **kwargs)

        monkeypatch.setattr("app.scraper._verify_dns_not_private", lambda host, port: None)
        monkeypatch.setattr("app.scraper.httpx.Client", _client_factory)

        with pytest.raises(ScraperError):
            fetch_price("https://shop.example.com/error")
