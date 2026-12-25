import platform


def register(api):
    """Komutlar otomatik olarak `plugin:hello-plugin:<ad>` namespace'ine kaydedilir."""
    @api.bind
    def status() -> dict:
        return {"python": platform.python_version(), "os": platform.system()}
