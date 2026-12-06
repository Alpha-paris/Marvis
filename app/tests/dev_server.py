"""Run the companion against the test doubles (for UI work without the real models)."""
import os, sys, threading, time
sys.argv = [sys.argv[0]]
import test_companion as t  # starts mocks + server on a random port
port = t.HTTPD.server_address[1]
open("/tmp/aig_port", "w").write(str(port))
print("dev server", t.BASE, flush=True)
while True: time.sleep(3600)
