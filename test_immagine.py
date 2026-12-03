"""Legacy smoke test; intentionally offline (no HTTP calls)."""
from security import is_amazon_image

if __name__ == "__main__":
    assert is_amazon_image("https://m.media-amazon.com/images/example.jpg")
    assert not is_amazon_image("https://example.invalid/m.media-amazon.com/image.jpg")
    print("Validazione URL: OK")
