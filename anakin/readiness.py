"""Read-only local readiness checks. No audio devices are opened."""
from anakin.actions import app_paths
from anakin.chat import MODEL, Ollama
from anakin.speech import SpeechJob


def inspect(speech_job=None, model=None):
    results = {}
    try:
        selected = model or MODEL
        available = Ollama(selected).available()
        results["Chat"] = (f"{selected} listed locally" if available else
                           f"{selected} unavailable · start existing Ollama and check its model list")
    except Exception:
        results["Chat"] = "Local model check failed · check Ollama"
    try:
        audit = (speech_job or SpeechJob("audit")).run()
        voices = len(audit.get("voices", []))
        recognizers = len(audit.get("recognizers", []))
        devices = audit.get("input_devices", 0)
        results["Voice"] = (f"{recognizers} desktop recognizer(s), {devices} input device(s), "
                            f"{voices} voice(s) · physical input and output untested")
        if not recognizers or not devices or not voices:
            results["Voice"] += " · check Windows speech and sound settings"
    except Exception:
        results["Voice"] = "Speech audit unavailable · check Windows System.Speech"
    try:
        paths = app_paths()
        present = [name for name, path in paths.items() if path.is_file()]
        missing = [name for name in paths if name not in present]
        results["Actions"] = ("Paths present: " + (", ".join(present) or "none") +
                              (" · missing: " + ", ".join(missing) if missing else "") +
                              " · launch untested")
    except Exception:
        results["Actions"] = "Windows system paths unavailable"
    return results
