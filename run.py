"""Start ELEX Automation:  python run.py   ->  http://127.0.0.1:5000"""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("ELEX_HOST", "127.0.0.1")
    port = int(os.environ.get("ELEX_PORT", "5000"))
    print(f"\n  ELEX Automation running at http://{host}:{port}\n")
    # threaded=True so media streaming, uploads and API polling work in parallel.
    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
