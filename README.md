# Anakin

A Windows-first personal AI assistant with a voice-first interface, local task journal, optional cloud chat and explicit approvals for supported actions.

**Version:** 0.11.0 (experimental developer preview). This project is under active development and is not a complete general-purpose autonomous assistant.

## What it does

- Voice-first desktop UI with an animated activity core and text chat.
- Local conversation and task storage using SQLite.
- Optional NVIDIA NIM cloud chat, configurable model, and streaming responses.
- Optional local Ollama integration using an existing installation.
- Draft, review and run supported tasks; inspect activity and human-readable results.
- Bounded, reviewed local-folder research and explicit approvals for launching Calculator or Notepad.

## Getting started

Requirements: Windows 10/11, Python 3.11 or newer, Microsoft Edge. The runtime uses the Python standard library. No model or API key is included.

1. Clone or download this repository.
2. From the repository directory, double-click `Launch ANAKIN.cmd`, or run:

       python -m anakin desktop

   For the legacy Tk UI, run `python -m anakin gui`.
3. For cloud chat, open **Settings**, select NVIDIA NIM, enter your own NVIDIA developer API key in the masked field, select a supported model, save the settings and run the connection test. Provider availability and costs depend on your account.
4. For local chat, start an existing Ollama installation and select an installed model. The application does not automatically download models.

## Voice

Choose **Talk** to capture a short utterance using Windows speech recognition, review the transcript, then send it. Choose **Read reply** to speak the last answer, or opt into the conversation session for automatic sending and playback after each Talk press. This is not continuous hands-free conversation.

## Data and safety

The default local journal is stored under `.anakin/` and is excluded from Git. It contains conversations, tasks and preferences; never publish it. API keys are session-only by default; optional persistence uses Windows DPAPI. Only use cloud features with data you are authorized to share. Cloud research requires a preview and explicit confirmation. Filtering is bounded and cannot detect all confidential material. Use your own credentials; do not put secrets in code or issues.

The desktop server binds to the loopback interface, with a per-launch authentication token and origin validation. It is intended for local use only, not public network exposure. The app does not isolate data from other processes running with your user permissions.

## Tests

From the repository directory:

       python -m unittest discover -s tests

The test suite includes synthetic NIM responses and local task, journal, bridge and UI workflow tests. Live Ollama tests are optional. Physical microphone performance, live provider availability, and broader platform support are not guaranteed. Weather, remote phone clients, always-online hosting and unrestricted general desktop automation are not implemented.

## Technology

Python, SQLite, HTML/CSS/JavaScript, Windows System.Speech, and Microsoft Edge app mode. The legacy interface uses Tk. No third-party binaries, models or fonts are redistributed.

## Project status

Experimental preview; feedback and contributions are welcome. Keep issues reproducible and omit credentials and private journal data.

## License

Anakin is released under the [MIT License](LICENSE).
