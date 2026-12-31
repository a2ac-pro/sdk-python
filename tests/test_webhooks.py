from a2ac import verify_webhook_signature

BODY = b'{"id":"evt_1","event":"ping"}'
HEADER = "t=1765372800,v1=dbc4a9a9681527b415f376cf96d4b00ebf49a91a913c7d1aa37d9993933bba45"


def test_accepts_the_signature_within_the_tolerance():
    assert verify_webhook_signature("whsec_test", HEADER, BODY, now=1765372900)
    assert verify_webhook_signature("whsec_test", HEADER, BODY.decode(), now=1765372900)


def test_rejects_a_changed_body_a_wrong_secret_and_an_old_timestamp():
    assert not verify_webhook_signature("whsec_test", HEADER, BODY + b" ", now=1765372900)
    assert not verify_webhook_signature("whsec_other", HEADER, BODY, now=1765372900)
    assert not verify_webhook_signature("whsec_test", HEADER, BODY, now=1765373200)
    assert not verify_webhook_signature("whsec_test", "garbage", BODY)
