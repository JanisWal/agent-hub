# Takes the programmer run from the throwaway hub the way the runner does (so the ticket lives in the web process).
import json, os, urllib.request
req = urllib.request.Request("http://127.0.0.1:8000/runner/claim", data=b"", method="POST",
                             headers={"Authorization": "Bearer " + os.environ["PROOF_RUNNER_TOKEN"]})
job = json.load(urllib.request.urlopen(req, timeout=60))["job"]
print(job["devices"]["ticket"])
open("/data/prompt.txt", "w").write(job["prompt"])
