"""Device fingerprint binding for miHoYo accounts.

Port of gsuid_core's device-binding flow (getFp -> deviceLogin -> saveDevice),
which is what makes a freshly-generated device fingerprint actually valid for a
miHoYo account. Starward performs this implicitly through its WebView2 login;
standalone scripts must do it explicitly.

Reference:
  - gsuid_core/utils/api/mys/base_request.py (device_login_and_save)
  - gsuid_core/utils/api/mys/api.py (GET_FP / DEVICE_LOGIN / SAVE_DEVICE)
  - gsuid_core/utils/api/mys/tools.py (generate_passport_ds, PD salt)
"""

import hashlib
import json
import random
import string
import time
import uuid

from scripts.config import MYS_APP_VERSION, MYS_USER_AGENT

# One phone profile tuple: (model, brand, product, device_type, hardware, board,
# screen, sdk, os, device_info).
PhoneProfile = tuple[str, str, str, str, str, str, str, str, str, str]

PD_SALT = "JwYDpKvLj6MrMqqYU6jTKF17KNO2PXoS"

GET_FP_URL = "https://public-data-api.mihoyo.com/device-fp/api/getFp"
DEVICE_LOGIN_URL = "https://bbs-api.miyoushe.com/apihub/api/deviceLogin"
SAVE_DEVICE_URL = "https://bbs-api.miyoushe.com/apihub/api/saveDevice"

_HEADER = {
    "x-rpc-app_version": MYS_APP_VERSION,
    "X-Requested-With": "com.mihoyo.hyperion",
    "User-Agent": MYS_USER_AGENT,
    "x-rpc-client_type": "5",
    "Referer": "https://webstatic.mihoyo.com/",
    "Origin": "https://webstatic.mihoyo.com/",
}


def _random_hex(length: int) -> str:
    return "".join(random.choices("0123456789abcdef", k=length))


def _generate_id(length: int = 64) -> str:
    chars = string.digits + string.ascii_uppercase
    return "".join(random.choices(chars, k=length))


def _generate_passport_ds(body: dict) -> str:
    """Generate the DS header for deviceLogin/saveDevice (passport salt)."""
    i = str(int(time.time()))
    r = "".join(random.sample(string.ascii_letters, 6))
    b = json.dumps(body)
    s = f"salt={PD_SALT}&t={i}&r={r}&b={b}&q="
    c = hashlib.md5(s.encode("utf-8")).hexdigest()
    return f"{i},{r},{c}"


# Realistic Android phone profiles used to build unique device fingerprints.
# A hardcoded single profile (the old OnePlus PHK110 from gsuid_core) is shared
# by thousands of bots and gets flagged by miHoYo's risk control, so we pick a
# random one and add random per-install values -> unique device_fp per install.
_PHONE_PROFILES: list[PhoneProfile] = [
    # model, brand, product, device_type, hardware, board, screen, sdk, os, device_info
    (
        "Pixel 7",
        "google",
        "cheetah",
        "Panther",
        "gs201",
        "gs201",
        "1080x2400",
        "33",
        "13",
        "google/cheetah/panther:13/TQ3A.230901.001/10816090:user/release-keys",
    ),
    (
        "Pixel 8",
        "google",
        "shiba",
        "shiba",
        "gsharklte",
        "gsharklte",
        "1080x2400",
        "34",
        "14",
        "google/shiba/shiba:14/UD1A.231105.003/10863350:user/release-keys",
    ),
    (
        "OnePlus 11",
        "OnePlus",
        "PHB110",
        "OP5943L1",
        "qcom",
        "kalama",
        "1440x3216",
        "34",
        "14",
        "OnePlus/PHB110/OP5943L1:14/UH1A.231105.004/T.1958361_7_1:user/release-keys",
    ),
    (
        "Xiaomi 13",
        "Xiaomi",
        "M18",
        "M18",
        "qcom",
        "fuxi",
        "1080x2400",
        "34",
        "14",
        "Xiaomi/M18/M18:14/UKQ1.231003.002/V816.0.4.0.UMCCNXM:user/release-keys",
    ),
    (
        "Redmi K60",
        "Redmi",
        "M2304KPN6C",
        "M2304KPN6C",
        "qcom",
        "marble",
        "1080x2400",
        "33",
        "13",
        "Redmi/M2304KPN6C/M2304KPN6C:13/TKQ1.220829.002/V14.0.7.0.TMMCNXM:user/release-keys",
    ),
    (
        "vivo X90",
        "vivo",
        "PD2236",
        "PD2236",
        "qcom",
        "kalama",
        "1260x2800",
        "34",
        "14",
        "vivo/PD2236/PD2236:14/UP1A.231005.007/compiler03191451:user/release-keys",
    ),
    (
        "OPPO Find X6",
        "OPPO",
        "PGFM10",
        "PGFM10",
        "qcom",
        "kalama",
        "1264x2772",
        "34",
        "14",
        "OPPO/PGFM10/PGFM10:14/UP1A.231005.007/S.1f8ebc2_1:user/release-keys",
    ),
]


def _random_ext_fields(profile: PhoneProfile) -> str:
    """Build randomized-but-plausible device ext_fields for the getFp call.

    The device info is unique per generation (random model + random ids), so the
    returned device_fp is unique to this install instead of a shared honeypot.
    """
    (
        model,
        brand,
        product,
        device_type,
        hardware,
        board,
        screen,
        sdk,
        osv,
        device_info,
    ) = profile
    build_time = str(random.randint(1700000000000, 1718000000000))
    oaid = _generate_id()
    display = f"{product}_{osv}.0.0.810(CN01)"
    return json.dumps(
        {
            "proxyStatus": 0,
            "isRoot": 0,
            "romCapacity": "512",
            "deviceName": product,
            "productName": product,
            "romRemain": str(random.randint(100000, 500000)),
            "hostname": "dg02-pool06-kvm" + str(random.randint(1, 99)),
            "screenSize": screen,
            "isTablet": 0,
            "aaid": _generate_id(),
            "model": model,
            "brand": brand,
            "hardware": hardware,
            "deviceType": device_type,
            "devId": "REL",
            "serialNumber": _random_hex(11),
            "sdCapacity": random.randint(400000, 600000),
            "buildTime": build_time,
            "buildUser": "root",
            "simState": random.choice([0, 1, 5]),
            "ramRemain": str(random.randint(150000, 300000)),
            "appUpdateTimeDiff": int(time.time() * 1000),
            "deviceInfo": device_info,
            "vaid": _generate_id(),
            "buildType": "user",
            "sdkVersion": sdk,
            "ui_mode": "UI_MODE_TYPE_NORMAL",
            "isMockLocation": 0,
            "cpuType": "arm64-v8a",
            "isAirMode": 0,
            "ringMode": random.randint(0, 2),
            "chargeStatus": random.randint(1, 3),
            "manufacturer": brand,
            "emulatorStatus": 0,
            "appMemory": "512",
            "osVersion": osv,
            "vendor": "中国联通",
            "accelerometer": f"{random.uniform(-2, 2):.4f}x{random.uniform(6, 9):.4f}x{random.uniform(6, 9):.4f}",
            "sdRemain": str(random.randint(150000, 300000)),
            "buildTags": "release-keys",
            "packageName": "com.mihoyo.hyperion",
            "networkType": "WiFi",
            "oaid": oaid,
            "debugStatus": 1,
            "ramCapacity": str(random.randint(400000, 600000)),
            "magnetometer": f"{random.uniform(-60, 60):.4f}x{random.uniform(-60, 60):.4f}x{random.uniform(-60, 60):.4f}",
            "display": display,
            "appInstallTimeDiff": str(int(time.time() * 1000)),
            "packageVersion": "2.20.2",
            "gyroscope": f"{random.uniform(-0.1, 0.1):.8f}x{random.uniform(-0.1, 0.1):.8f}x{random.uniform(-0.1, 0.1):.8f}",
            "batteryStatus": random.randint(20, 100),
            "hasKeyboard": 0,
            "board": board,
        }
    )


def get_device_fp(
    device_id: str, timeout: int = 15, profile: PhoneProfile | None = None
) -> str | None:
    """Call getFp to obtain a fresh device fingerprint bound to `device_id`.

    The ext_fields are randomized so the resulting fingerprint is unique to this
    install (the old hardcoded profile produced one shared fp for all users).
    `profile` pins the fake phone model; when omitted a random one is picked.
    """
    import httpx

    if profile is None:
        profile = random.choice(_PHONE_PROFILES)
    ext_fields = _random_ext_fields(profile)

    body = {
        "device_id": _random_hex(16),
        "seed_id": str(uuid.uuid4()),
        "platform": "2",
        "seed_time": str(int(time.time() * 1000)),
        "ext_fields": ext_fields,
        "app_name": "bbs_cn",
        "bbs_device_id": device_id,
        "device_fp": _random_hex(13),
    }

    headers = dict(_HEADER)
    headers["Content-Type"] = "application/json"
    headers["Accept"] = "application/json"
    try:
        resp = httpx.post(GET_FP_URL, json=body, headers=headers, timeout=timeout)
        data = resp.json()
        if data.get("retcode") == 0 and data.get("data", {}).get("code") == 200:
            return data["data"].get("device_fp")
    except Exception:
        pass
    return None


def bind_device(
    device_id: str,
    device_fp: str,
    cookie: str,
    timeout: int = 15,
    profile: PhoneProfile | None = None,
) -> bool:
    """Bind a device fingerprint to the account via deviceLogin + saveDevice.

    `profile` should be the same phone profile used for get_device_fp so the
    device story (model / os version) stays consistent across the two calls.
    """
    import httpx

    if profile is None:
        profile = random.choice(_PHONE_PROFILES)
    (
        model,
        brand,
        _product,
        _device_type,
        _hardware,
        _board,
        _screen,
        _sdk,
        osv,
        _info,
    ) = profile

    body = {
        "app_version": MYS_APP_VERSION,
        "device_id": device_id,
        "device_name": f"{brand}{model}",
        "os_version": osv,
        "platform": "Android",
        "registration_id": _random_hex(19),
    }

    headers = dict(_HEADER)
    headers.update(
        {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-rpc-device_id": device_id,
            "x-rpc-device_fp": device_fp,
            "x-rpc-device_name": f"{brand} {model}",
            "x-rpc-device_model": model,
            "x-rpc-csm_source": "myself",
            "Referer": "https://app.mihoyo.com",
            "Host": "bbs-api.miyoushe.com",
            "DS": _generate_passport_ds(body),
            "Cookie": cookie,
        }
    )

    ok = True
    for url in (DEVICE_LOGIN_URL, SAVE_DEVICE_URL):
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=timeout)
            data = resp.json()
            if data.get("retcode") != 0:
                ok = False
        except Exception:
            ok = False
    return ok


def ensure_device_bound(device_id: str, current_fp: str, cookie: str) -> str:
    """Ensure the device is bound; returns a usable device_fp.

    Generates a fresh fp, binds it to the account with `cookie`, and returns the
    new fp (or the current fp if anything fails). One phone profile is picked
    per binding and shared by getFp + deviceLogin so both calls tell the same
    device story.
    """
    profile = random.choice(_PHONE_PROFILES)
    new_fp = get_device_fp(device_id, profile=profile)
    if new_fp and bind_device(device_id, new_fp, cookie, profile=profile):
        return new_fp
    return current_fp
