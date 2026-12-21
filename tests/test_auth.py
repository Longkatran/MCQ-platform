from mcqapp.ui import auth


def test_password_matches():
    assert auth.password_matches("bí mật 123", "bí mật 123")
    assert not auth.password_matches("bi mat 123", "bí mật 123")
    assert not auth.password_matches("", "x")


def test_password_from_env(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "abc")
    assert auth.configured_password() == "abc"
