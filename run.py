import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("LOADOUT_HOST", "127.0.0.1")
    port = int(os.environ.get("LOADOUT_PORT", "5000"))
    app.run(debug=debug, host=host, port=port)
