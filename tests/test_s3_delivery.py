from cloud.aws.s3_delivery import bucket_from_origin_domain


def test_bucket_from_rest_origin():
    assert bucket_from_origin_domain("my-site.s3.ap-south-1.amazonaws.com") == "my-site"


def test_bucket_from_website_origin():
    assert bucket_from_origin_domain("my-site.s3-website-ap-south-1.amazonaws.com") == "my-site"
    assert bucket_from_origin_domain("my-site.s3-website.ap-south-1.amazonaws.com") == "my-site"


def test_bucket_from_legacy_s3_origin():
    assert bucket_from_origin_domain("my-site.s3-us-west-2.amazonaws.com") == "my-site"


def test_cloudfront_or_empty_origin_is_not_a_bucket():
    assert bucket_from_origin_domain("d111111abcdef8.cloudfront.net") == ""
    assert bucket_from_origin_domain("s3.amazonaws.com") == ""
    assert bucket_from_origin_domain("") == ""
