"""Stand-in for `agy -p= --input-format stream-json --output-format stream-json` in tests.

Echoes each prompt back as the agent's reply. A prompt containing "hang" never finishes (for stop tests).
"""
import json
import os
import signal
import sys
import time


def out(obj):
    print(json.dumps(obj), flush=True)


if os.environ.get("FAKE_AGY_ARGS"):  # tests read the command line of every start
    with open(os.environ["FAKE_AGY_ARGS"], "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
conv = "fake-conv-1"
if "--conversation" in sys.argv:
    conv = sys.argv[sys.argv.index("--conversation") + 1]
out({"event": "init", "conversation_id": conv, "init": {"cwd": "."}})


def interrupted(*_):  # like real agy on CTRL_BREAK: a result line, then exit code 1
    out({"event": "result", "result": {"conversation_id": conv, "status": "ERROR", "error": "interrupted",
                                       "finished_reason": "interrupted"}})
    sys.exit(1)


signal.signal(getattr(signal, "SIGBREAK", signal.SIGINT), interrupted)
for line in sys.stdin:
    msg = json.loads(line)
    text = msg["message"]["content"]
    out({"event": "step_update", "step_update": {"conversation_id": conv, "step_type": "user_input", "state": "DONE"}})
    if "hang" in text:
        out({"event": "step_update", "step_update": {"conversation_id": conv, "step_type": "agent_response",
                                                     "state": "ACTIVE", "text_delta": "working"}})
        while True:
            time.sleep(0.1)
    out({"event": "step_update", "step_update": {"conversation_id": conv, "step_type": "agent_response",
                                                 "state": "DONE", "text_delta": "echo: " + text,
                                                 "usage": {"input_tokens": 10, "output_tokens": 2,
                                                           "cache_read_tokens": 0}}})
    out({"event": "result", "result": {"conversation_id": conv, "status": "SUCCESS", "response": "echo: " + text,
                                       "usage": {"input_tokens": 999, "output_tokens": 999}}})
