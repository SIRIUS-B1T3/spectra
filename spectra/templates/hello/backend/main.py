from spectra import App

app = App()


@app.bind
def hello(name: str = "dünya") -> str:
    """Frontend'den `invoke("hello", { name })` ile çağrılır."""
    return f"Merhaba, {name}!"


if __name__ == "__main__":
    raise SystemExit(app.run())
