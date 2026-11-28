import http.client
import subprocess
import urllib.request


def synthetic_requests():
    urllib.request.urlopen("https://example.invalid/synthetic/catalog")
    http.client.HTTPSConnection("synthetic.example.invalid").connect()
    subprocess.run(['wget', "https://example.invalid/synthetic/artifact"], check=True)
    subprocess.run(['git', 'status'], check=True)
