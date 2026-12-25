from spectra import App

app = App()

# Frontend'in çağıracağı komutları `@app.bind` ile ekleyin:
#
# @app.bind
# def komut(girdi: str) -> str: ...

if __name__ == "__main__":
    raise SystemExit(app.run())
