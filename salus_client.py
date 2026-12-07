"""Reference client for the Salus RT310i cloud (Arrayent), reconstructed from the Android app.

Usage:
    SALUS_USER=you@mail SALUS_PASS=secret python3 salus_client.py
    python3 salus_client.py set 21.5
"""
import hashlib
import json
import os
import ssl
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

V1 = "https://sal-emea-p01-api.arrayent.com/zdk/services/zamapi/"
V2 = "https://sal-emea-p01-api.arrayent.com/acc/applications/"
APP_NAME = "SalusService"

# python.org builds on macOS ship without CA roots; fall back to the system bundle.
_SSL = ssl.create_default_context(
    cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
)

# Schedule chars: value = ord(c) - 48, except the app's table uses '-' for 47 and "'" for 48.
_CCTT_FIX = {"-": 47, "'": 48}


def _cctt(c):
    return _CCTT_FIX.get(c, ord(c) - 48)


def decode_heat_schedule(s):
    """'4NA0...' -> [('04:30', 17.0), ...]; empty '0000' slots are dropped."""
    s = s.replace("&lt;", "<").replace("&gt;", ">").strip()
    out = []
    for i in range(0, len(s) - 3, 4):
        h, m, t, f = (_cctt(c) for c in s[i:i + 4])
        if (h, m, t, f) != (0, 0, 0, 0):
            out.append((f"{h:02d}:{m:02d}", t + f / 10))
    return out


def encode_heat_schedule(periods):
    """[('04:30', 17.0), ...] (1-6 periods) -> 24-char string, padded with '0000' at the front."""
    if not 1 <= len(periods) <= 6:
        raise ValueError("a day needs 1 to 6 periods")
    rev = {v: k for k, v in _CCTT_FIX.items()}
    enc = lambda n: rev.get(n, chr(n + 48))
    slots = []
    for hhmm, temp in periods:
        h, m = map(int, hhmm.split(":"))
        tenths = int(round(temp * 10))
        if not (0 <= h <= 23 and m in (0, 10, 20, 30, 40, 50)):
            raise ValueError(f"bad time {hhmm}: hours 0-23, minutes in steps of 10")
        if not (50 <= tenths <= 350 and tenths % 5 == 0):
            raise ValueError(f"bad temperature {temp}: 5.0-35.0 in steps of 0.5")
        slots.append((h, m, tenths // 10, tenths % 10))
    slots.sort()
    if len({(h, m) for h, m, _, _ in slots}) != len(slots):
        raise ValueError("two periods start at the same time")
    slots = [(0, 0, 0, 0)] * (6 - len(slots)) + slots
    return "".join(enc(h) + enc(m) + enc(t) + enc(f) for h, m, t, f in slots)


SCHEDULE_ALL, SCHEDULE_5_2, SCHEDULE_INDIVIDUAL = "0", "1", "2"


def build_schedule_attrs(schedule_type, days, zone="A"):
    """Attributes for one setMultiDeviceAttributes2 call that saves a whole week.

    schedule_type "0": days = {"all": periods}
    schedule_type "1": days = {"weekdays": periods, "weekend": periods}
    schedule_type "2": days = {0: periods, ..., 6: periods}  (0 = Monday)
    """
    if schedule_type == SCHEDULE_ALL:
        per_day = [days["all"]] * 7
    elif schedule_type == SCHEDULE_5_2:
        per_day = [days["weekdays"]] * 5 + [days["weekend"]] * 2
    elif schedule_type == SCHEDULE_INDIVIDUAL:
        per_day = [days[i] for i in range(7)]
    else:
        raise ValueError("schedule_type must be '0', '1' or '2'")
    attrs = {f"{zone}86": schedule_type}
    for i, periods in enumerate(per_day):
        attrs[f"{zone}0{i}"] = encode_heat_schedule(periods)
    return attrs


def _http(url, data=None, content_type=None):
    req = urllib.request.Request(url, data=data)
    if content_type:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=60, context=_SSL) as r:
        return r.read().decode()


class Salus:
    def __init__(self, username, password):
        self.username = username
        self.password = password
        self.token = None
        self.user_id = None

    def login(self):
        body = json.dumps({
            "username": self.username,
            "password": hashlib.md5(self.password.encode()).hexdigest(),
        }).encode()
        resp = json.loads(_http(f"{V2}{APP_NAME}/sessions", body, "application/json"))
        self.token, self.user_id = resp["securityToken"], resp["userId"]

    def call(self, method, **params):
        params["secToken"] = self.token
        data = urllib.parse.urlencode(params).encode()
        root = ET.fromstring(_http(V1 + method, data, "application/x-www-form-urlencoded"))
        return root

    def devices(self):
        root = self.call("getDeviceList", userId=self.user_id)
        return [{c.tag: c.text for c in d} for d in root.iter("devList")]

    def device_type_ids(self):
        root = self.call("getDeviceTypeList")
        return [{c.tag: c.text for c in t} for t in root]

    def attributes(self, dev_id, device_type_id):
        root = self.call("getDeviceAttributesWithValues", devId=dev_id, deviceTypeId=device_type_id)
        return {a.findtext("name"): a.findtext("value") for a in root.iter("attrList")}

    def set_attributes(self, dev_id, attrs):
        params = {"devId": dev_id}
        for i, (k, v) in enumerate(attrs.items(), 1):
            params[f"name{i}"] = k
            params[f"value{i}"] = str(v)
        return ET.tostring(self.call("setMultiDeviceAttributes2", **params), encoding="unicode")


if __name__ == "__main__":
    s = Salus(os.environ["SALUS_USER"], os.environ["SALUS_PASS"])
    s.login()
    print("userId:", s.user_id)
    devs = s.devices()
    print("devices:", devs)
    types = s.device_type_ids()
    print("device types:", types)
    dev = devs[0]
    attrs = s.attributes(dev["devId"], dev["typeId"])
    for k in sorted(attrs):
        print(f"  {k} = {attrs[k]}")
    print(f"\nNow {int(attrs['A84']) / 100}°C, target {int(attrs['A85']) / 100}°C, "
          f"heating={'yes' if attrs.get('A87') == '1' else 'no'}, online={attrs.get('online')}")
    for i, day in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
        if attrs.get(f"A0{i}"):
            print(day, decode_heat_schedule(attrs[f"A0{i}"]))
    if len(sys.argv) == 3 and sys.argv[1] == "set":
        target = int(round(float(sys.argv[2]) * 100))
        print(s.set_attributes(dev["devId"], {"A85": target, "A88": 1}))
