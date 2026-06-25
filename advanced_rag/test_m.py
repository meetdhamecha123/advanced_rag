import urllib.request
import json
import time

def test_stream():
    req = urllib.request.Request(
        "http://127.0.0.1:8000/api/v1/db/nl-query/stream",
        data=json.dumps({
            "question": "give me 3 records from chat history",
            "connection_ids": ["b314b829-7653-465e-a1b3-769db36cb566"]
        }).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    print("Sending request...")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            print("Response status:", response.status)
            for line in response:
                print(">>>", line.decode('utf-8').strip())
    except Exception as e:
        print("Error:", e)

if __name__ == "__main__":
    test_stream()
