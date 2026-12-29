"""Local model inventory and persisted selection."""
import http.client
import json

from anakin.chat import MODEL


def model_health():
    """Read loopback inventory without loading or pulling a model."""
    connection = None
    try:
        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=4)
        connection.request("GET", "/api/tags")
        response = connection.getresponse()
        if response.status != 200:
            return {"state": "error", "models": [], "detail": "HTTP " + str(response.status)}
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Inventory too large")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ValueError("Invalid inventory")
        models = sorted({item["name"] for item in data["models"]
                         if isinstance(item, dict) and isinstance(item.get("name"), str)
                         and not item.get("remote_model") and not item.get("remote_host")
                         and not item["name"].lower().endswith((":cloud", "-cloud"))})
        return {"state": "ready" if models else "empty", "models": models, "detail": ""}
    except OSError:
        return {"state": "offline", "models": [], "detail": "Start the existing Ollama app, then Refresh."}
    except (ValueError, http.client.HTTPException, TypeError):
        return {"state": "error", "models": [], "detail": "Invalid local inventory; check Ollama, then Refresh."}
    finally:
        if connection:
            connection.close()


def installed_models():
    return model_health()["models"]


class ModelSettings:
    def __init__(self, journal):
        self.journal = journal
        with journal.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def selected(self):
        with self.journal.connection() as db:
            row = db.execute("SELECT value FROM preferences WHERE key = 'model'").fetchone()
            return row[0] if row else MODEL

    def select(self, model, inventory):
        if model not in inventory:
            raise ValueError("Choose an installed local model")
        with self.journal.connection() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES ('model', ?)", (model,))
