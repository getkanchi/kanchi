import pytest

from config import mask_sensitive_url


@pytest.mark.parametrize(
    ("url", "masked"),
    [
        (
            "amqp://u:s3cret@rabbit1:5672//;amqp://u:s3cret@rabbit2:5672//",
            "amqp://u:******@rabbit1:5672//;amqp://u:******@rabbit2:5672//",
        ),
        ("redis://:pw@redis:6379/0", "redis://:******@redis:6379/0"),
        (
            "rediss://redis:6379/0?password=s3cret&ssl_cert_reqs=none",
            "rediss://redis:6379/0?password=******&ssl_cert_reqs=none",
        ),
        ("sqs://AKIAXXX:secretkey@", "sqs://AKIAXXX:******@"),
        (
            "sqs://?aws_secret_access_key=abc&region=eu",
            "sqs://?aws_secret_access_key=******&region=eu",
        ),
        (
            "postgresql+psycopg://k:p%40ss@db:5432/kanchi?sslmode=require",
            "postgresql+psycopg://k:******@db:5432/kanchi?sslmode=require",
        ),
        ("amqp://u:pa/ss@host/vhost", "amqp://u:******@host/vhost"),
        ("amqp://u:p@ss@[::1]:5672/vh", "amqp://u:******@[::1]:5672/vh"),
        ("amqp://guest@localhost//", "amqp://guest@localhost//"),
        ("sqlite:///kanchi.db", "sqlite:///kanchi.db"),
        (None, None),
        ("", ""),
    ],
)
def test_mask_sensitive_url(url, masked):
    assert mask_sensitive_url(url) == masked
