"""Antwortet der Kern? Fragt Docker einmal in der Minute, daher so klein wie möglich."""
import http.client
import ssl

line = http.client.HTTPSConnection("127.0.0.1", 27247, timeout=8, context=ssl._create_unverified_context())   # fragt sich selbst
line.request("GET", "/lebt", headers={"Connection": "close"})     # sonst wartet der Kern auf eine zweite Frage
raise SystemExit(line.getresponse().status != 200)
