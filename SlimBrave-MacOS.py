#!/usr/bin/env python3
# SlimBrave - Revived - v1.2.2 (macOS)

import subprocess
import sys
import os
import shutil
import time
import base64

BREW_INSTALLED_SOMETHING = False

import json
import tempfile
import unicodedata
from urllib.parse import urlsplit

def validate_dns(mode, template):
    if not isinstance(template, str) or len(template) > 4096 or any(
            unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in template):
        raise ValueError("Invalid DoH template text.")
    if mode in ("Secure", "Custom") and not template.strip():
        raise ValueError("Secure DNS requires an HTTPS DoH template.")
    if mode in ("Automatic", "Secure", "Custom"):
        for token in template.split():
            url = token[:-6] if token.endswith("{?dns}") else token
            uri = urlsplit(url)
            if (any(c in url for c in "{}#\\") or uri.scheme != "https" or not uri.hostname
                    or uri.username is not None or uri.password is not None):
                raise ValueError("Use an HTTPS DoH endpoint, optionally ending in {?dns}.")
            _ = uri.port


def read_import(path, feature_map, options):
    def unique(pairs):
        result = {}
        seen = set()
        for key, value in pairs:
            folded = key.casefold()
            if not key or folded in seen:
                raise ValueError("Empty or duplicate JSON key.")
            seen.add(folded)
            result[key] = value
        return result

    with open(path, "rb") as stream:
        raw = stream.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("Settings file exceeds 1 MiB.")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected a settings object.")
    features, perms = data.get("Features", []), data.get("Permissions", {})
    if not isinstance(features, list) or not isinstance(perms, dict):
        raise ValueError("Expected a Features array and Permissions object.")
    notes = ["Unknown field: " + ascii(k)[:80] for k in sorted(data.keys() -
             {"Features", "Permissions", "SafeBrowsing", "DnsMode", "DnsTemplate"})]
    selected, settings = {}, {}
    for key in features:
        if not isinstance(key, str) or key not in feature_map:
            notes.append("Ignored feature: " + (ascii(key)[:80] if isinstance(key, str) else "non-string"))
            continue
        real = feature_map[key]
        if real in selected and selected[real] != key:
            notes.append("Replaced conflicting feature: " + selected[real])
        selected[real] = key
    for key, val in perms.items():
        if key not in options or not isinstance(val, str) or val not in options[key]:
            notes.append("Ignored permission or value: " + ascii(key)[:80])
        elif val != "Not Set":
            settings[key] = val
    sb, mode, template = (data.get("SafeBrowsing", ""), data.get("DnsMode", ""),
                          data.get("DnsTemplate", ""))
    if sb not in ("", "On", "Off") or mode not in ("", "Automatic", "Off", "Secure", "Custom"):
        raise ValueError("Invalid Safe Browsing or DNS mode.")
    validate_dns(mode, template)
    if not (selected or settings or sb or mode):
        raise ValueError("No applicable settings; current selections were preserved.")
    return dict(Features=list(selected.values()), Permissions=settings, SafeBrowsing=sb,
                DnsMode=mode, DnsTemplate=template), notes


def print_step(msg):
    print(f"\n[SlimBrave] {msg}")

def prompt_yes_no(question):
    while True:
        ans = input(f"{question} [y/n]: ").strip().lower()
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print("Please answer 'y' or 'n'.")

def get_brew_prefix():
    if os.path.exists("/opt/homebrew/bin/brew"):
        return "/opt/homebrew"
    if os.path.exists("/usr/local/bin/brew"):
        return "/usr/local"
    return None

def check_homebrew():
    global BREW_INSTALLED_SOMETHING
    if shutil.which("brew"):
        print_step("Homebrew found.")
        return True

    print_step("Homebrew not found.")
    print("Homebrew is required if SlimBrave needs to install a modern Python/Tk environment.")
    if not prompt_yes_no("Install Homebrew now?"):
        print_step("Cannot continue without Homebrew. Exiting.")
        sys.exit(1)

    print_step("Installing Homebrew – this may take a few minutes…")
    install_cmd = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
    try:
        subprocess.run(install_cmd, shell=True, check=True)
    except subprocess.CalledProcessError:
        print_step("Homebrew installation failed. Please install it manually from https://brew.sh")
        sys.exit(1)

    brew_prefix = get_brew_prefix()
    if brew_prefix:
        os.environ["PATH"] = f"{brew_prefix}/bin:{os.environ['PATH']}"

    if shutil.which("brew"):
        BREW_INSTALLED_SOMETHING = True
        print_step("Homebrew installed successfully.")
        return True

    print_step("Homebrew still not available. Exiting.")
    sys.exit(1)

def is_homebrew_python():
    brew_prefix = get_brew_prefix()
    if not brew_prefix:
        return False
    return os.path.abspath(sys.executable).startswith(brew_prefix)

def get_brew_python_binary():
    brew_prefix = get_brew_prefix()
    if not brew_prefix:
        return None

    try:
        res = subprocess.run(["brew", "--prefix", "python3"], capture_output=True, text=True, check=True)
        keg_path = res.stdout.strip()
        bin_path = os.path.join(keg_path, "bin", "python3")
        if os.path.exists(bin_path):
            return bin_path
    except Exception:
        pass

    bin_dir = os.path.join(brew_prefix, "bin")
    if os.path.exists(bin_dir):
        for minor_ver in range(15, 7, -1):
            versioned_path = os.path.join(bin_dir, f"python3.{minor_ver}")
            if os.path.exists(versioned_path):
                return versioned_path

    generic_path = os.path.join(brew_prefix, "bin", "python3")
    if os.path.exists(generic_path):
        return generic_path

    return None

def get_tk_version():
    try:
        import tkinter
        return tkinter.TkVersion
    except Exception:
        return 0

def check_python_and_tk():
    global BREW_INSTALLED_SOMETHING
    brew_prefix = get_brew_prefix()
    if not brew_prefix:
        return

    print_step(f"Current Python: {sys.executable}")

    if not is_homebrew_python():
        existing_brew_python = get_brew_python_binary()
        if existing_brew_python:
            print_step("System Python detected. Silently handing off to Homebrew Python...")
            os.execv(existing_brew_python, [existing_brew_python] + sys.argv)
            
        print_step("You are using the system Python, which often ships with an old/deprecated Tcl/Tk.")
        if prompt_yes_no("Install Homebrew Python with Tkinter now?"):
            print_step("Installing Homebrew Python + Tk…")
            subprocess.run(["brew", "install", "python-tk"], check=True)
            BREW_INSTALLED_SOMETHING = True
            
            new_python = get_brew_python_binary()
            if not new_python:
                print_step("Installation succeeded but could not find the new Python binary. Exiting.")
                sys.exit(1)
            print_step(f"Relaunching with {new_python} …")
            os.execv(new_python, [new_python] + sys.argv)
        else:
            print_step("A modern Python/Tk is required. Exiting.")
            sys.exit(1)

    tk_ver = get_tk_version()
    print_step(f"Tk version: {tk_ver}")
    if tk_ver < 8.6:
        print_step("Your Tkinter is outdated.")
        if prompt_yes_no("Install/upgrade python-tk via Homebrew?"):
            print_step("Installing python-tk…")
            subprocess.run(["brew", "install", "python-tk"], check=True)
            BREW_INSTALLED_SOMETHING = True
            print_step("Relaunching to use the updated Tk…")
            os.execv(sys.executable, [sys.executable] + sys.argv)
        else:
            print_step("Cannot run without a working Tk. Exiting.")
            sys.exit(1)

def run_cleanup():
    if shutil.which("brew") and BREW_INSTALLED_SOMETHING:
        print_step("Running brew cleanup…")
        subprocess.run(["brew", "cleanup"], check=False)

def dependency_setup():
    print("=" * 60)
    print(" SlimBrave – Dependency Check")
    print("=" * 60)

    check_homebrew()
    check_python_and_tk()
    run_cleanup()

    print_step("All required dependencies OK. Launching SlimBrave interface…")
    time.sleep(1)

def main():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    import json
    import datetime
    import plistlib
    import tempfile
    import uuid

    CONFIG_DIR = os.path.expanduser("~/.config/slimbrave")
    STATE_FILE = os.path.join(CONFIG_DIR, "SlimBraveState.json")
    LOG_FILE = os.path.join(CONFIG_DIR, "SlimBrave.log")
    USER_MANAGED_PREFS_DIR = os.path.expanduser("~/Library/Managed Preferences")

    os.makedirs(CONFIG_DIR, exist_ok=True)
    os.makedirs(USER_MANAGED_PREFS_DIR, exist_ok=True)

    DOMAIN = ""
    USER_MANAGED_PREFS_FILE = ""
    SYSTEM_MANAGED_PREFS_FILE = ""
    BRAVE_SUPPORT_DIR = ""
    BRAVE_USER_DATA_DIR = ""
    BRAVE_DEFAULT_PROFILE_DIR = ""
    BRAVE_LOCAL_STATE_FILE = ""
    BRAVE_CACHE_DIR = ""
    current_channel_info = {}

    def update_paths_for_channel(channel_info):
        nonlocal DOMAIN, USER_MANAGED_PREFS_FILE, SYSTEM_MANAGED_PREFS_FILE
        nonlocal BRAVE_SUPPORT_DIR, BRAVE_USER_DATA_DIR, BRAVE_DEFAULT_PROFILE_DIR
        nonlocal BRAVE_LOCAL_STATE_FILE, BRAVE_CACHE_DIR

        DOMAIN = channel_info["Domain"]
        USER_MANAGED_PREFS_FILE = os.path.join(USER_MANAGED_PREFS_DIR, f"{DOMAIN}.plist")
        SYSTEM_MANAGED_PREFS_FILE = os.path.join("/Library/Managed Preferences", f"{DOMAIN}.plist")

        BRAVE_SUPPORT_DIR = os.path.expanduser(f"~/Library/Application Support/BraveSoftware/{channel_info['Dir']}")
        BRAVE_USER_DATA_DIR = BRAVE_SUPPORT_DIR
        BRAVE_DEFAULT_PROFILE_DIR = os.path.join(BRAVE_USER_DATA_DIR, "Default")
        BRAVE_LOCAL_STATE_FILE = os.path.join(BRAVE_USER_DATA_DIR, "Local State")
        BRAVE_CACHE_DIR = os.path.expanduser(f"~/Library/Caches/BraveSoftware/{channel_info['Dir']}")

    def write_log(message):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{timestamp} - {message}\n")

    write_log("SlimBrave UI started.")

    telemetry_features = [
        {"Name": "Disable Metrics Reporting", "Key": "MetricsReportingEnabled", "Value": False, "Type": "bool", "ToolTip": 'Stops crash-report uploads; Brave does not send Chromium usage statistics.'},
        {"Name": "Disable URL Data Collection", "Key": "UrlKeyedAnonymizedDataCollectionEnabled", "Value": False, "Type": "bool", "ToolTip": "Stops sending anonymized URLs to help improve the browser.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable P3A Telemetry", "Key": "BraveP3AEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables Privacy-Preserving Product Analytics completely.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Daily Stats Ping", "Key": "BraveStatsPingEnabled", "Value": False, "Type": "bool", "ToolTip": "Stops the daily active user ping.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Web Discovery", "Key": "BraveWebDiscoveryEnabled", "Value": False, "Type": "bool", "ToolTip": "Prevents anonymous search/browsing data from being sent to Brave Search.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Limit Variations", "Key": "ChromeVariations", "Value": 1, "Type": "int", "ToolTip": 'Limits server-side studies to critical fixes; browser updates are unaffected. Can suppress fingerprint masking, clean-link copying and image metadata stripping. Restart Brave.'},
    ]

    privacy_features = [
        {"Name": "Disable Autofill (Addresses)", "Key": "AutofillAddressEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables saving and autofilling addresses.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Autofill (Credit Cards)", "Key": "AutofillCreditCardEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables saving and autofilling credit cards.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Password Manager", "Key": "PasswordManagerEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables the built-in password manager.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Browser Sign-in", "Key": "BrowserSignin", "Value": 0, "Type": "int", "ToolTip": "Prevents syncing your data to cloud accounts.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable WebRTC IP Leak", "Key": "WebRtcIPHandling", "Value": "disable_non_proxied_udp", "Type": "string", "ToolTip": "Restricts non-proxied WebRTC UDP; can affect calls and is not a VPN leak guarantee.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable QUIC Protocol", "Key": "QuicAllowed", "Value": False, "Type": "bool", "ToolTip": "Disables QUIC for web requests; WebRTC and WebTransport can still use UDP.\n\nSuggested Settings for Privacy: Unticked | Security: Ticked"},
        {"Name": "Block Third Party Cookies", "Key": "BlockThirdPartyCookies", "Value": True, "Type": "bool", "ToolTip": "Blocks all third-party tracking cookies.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Enable Global Privacy Control", "Key": "BraveGlobalPrivacyControlEnabled", "Value": True, "Type": "bool", "ToolTip": "Enables GPC to tell sites not to sell or share your data.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Enable De-AMP", "Key": "BraveDeAmpEnabled", "Value": True, "Type": "bool", "ToolTip": "Bypasses Google AMP pages and redirects you to the original website.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Enable Debouncing", "Key": "BraveDebouncingEnabled", "Value": True, "Type": "bool", "ToolTip": "Skips known tracking redirect hops before you reach your destination.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Strip URL Trackers", "Key": "BraveTrackingQueryParametersFilteringEnabled", "Value": True, "Type": "bool", "ToolTip": "Automatically removes tracking parameters from URLs.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Reduce Language Fingerprinting", "Key": "BraveReduceLanguageEnabled", "Value": True, "Type": "bool", "ToolTip": "Reduces the language data sent to sites to prevent fingerprinting.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Force Download Prompts", "Key": "PromptForDownloadLocation", "Value": True, "Type": "bool", "ToolTip": "Prompts for a download location; does not guarantee protection from malicious downloads.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Clear Data on Exit", "Key": "ClearBrowsingDataOnExitList", "Value": [
            "browsing_history", "download_history", "cookies_and_other_site_data", 
            "cached_images_and_files", "password_signin", "autofill", "site_settings", "hosted_app_data"
        ], "Type": "array", "ToolTip": "Wipes cookies, cache, history, saved passwords, autofill and site settings every time Brave closes.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Force HTTPS-Only Mode", "Key": "HttpsOnlyMode", "Value": "force_enabled", "Type": "string", "ToolTip": 'Requests strict HTTPS upgrades. Where Brave uses Chromium HTTPS-First, this may seed the setting rather than lock it. Check brave://settings/security.'},
        {"Name": "Disable Network Prediction", "Key": "NetworkPredictionOptions", "Value": 2, "Type": "int", "ToolTip": "Stops speculative DNS lookups and preconnects to sites you never clicked.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Password Leak Detection", "Key": "PasswordLeakDetectionEnabled", "Value": False, "Type": "bool", "ToolTip": "Pins the Google-backed leak check off as managed policy.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
    ]

    brave_features = [
        {"Name": "Disable Rewards and Sponsored Images", "Key": "BraveRewardsDisabled", "Value": True, "Type": "bool", "ToolTip": "Disables Rewards and Brave-sponsored new tab imagery, not Brave Search ads. Some background ads key fetching may remain.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Brave Wallet", "Key": "BraveWalletDisabled", "Value": True, "Type": "bool", "ToolTip": "Disables the built-in Brave Crypto Wallet.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Brave VPN", "Key": "BraveVPNDisabled", "Value": True, "Type": "bool", "ToolTip": "Removes the Brave VPN integration and prompts.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Brave AI Chat", "Key": "BraveAIChatEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables Brave Leo (AI Chat) integration.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Local AI (On-Device)", "Key": "BraveLocalAIEnabled", "Value": False, "Type": "bool", "ToolTip": "Keeps on-device Local AI off. It is off by default on Release but on in Beta and Nightly.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Tor", "Key": "TorDisabled", "Value": True, "Type": "bool", "ToolTip": "Disables built-in Tor window support.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Sync", "Key": "SyncDisabled", "Value": True, "Type": "bool", "ToolTip": 'Disables Sync and removes this device from its sync chain. Rejoin with a code after lifting the policy.'},
        {"Name": "Disable Brave News", "Key": "BraveNewsDisabled", "Value": True, "Type": "bool", "ToolTip": "Disables the Brave News feed on the New Tab page.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Brave Talk", "Key": "BraveTalkDisabled", "Value": True, "Type": "bool", "ToolTip": "Removes the built-in video calling integration.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Speedreader", "Key": "BraveSpeedreaderEnabled", "Value": False, "Type": "bool", "ToolTip": "Completely disables the Speedreader feature, reader mode, and automatic prompts.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Wayback Machine Prompts", "Key": "BraveWaybackMachineEnabled", "Value": False, "Type": "bool", "ToolTip": "Stops Brave from asking to search the Internet Archive when you hit a 404 error.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Email Aliases", "Key": "EmailAliasesEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables Brave's Email Aliases forwarding feature.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
    ]

    perf_features = [
        {"Name": "Always Open PDF Externally", "Key": "AlwaysOpenPdfExternally", "Value": True, "Type": "bool", "ToolTip": "Forces PDFs to download and open in your system viewer instead of the browser.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Disable Translate", "Key": "TranslateEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables automatic translation prompts.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Disable Spellcheck", "Key": "SpellcheckEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables the built-in spellchecker completely to save CPU cycles.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Disable Enhanced Spell Check", "Key": "SpellCheckServiceEnabled", "Value": False, "Type": "bool", "ToolTip": "Drops the Google web-service callout while keeping offline spellcheck active.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Search Suggestions", "Key": "SearchSuggestEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables predictive search suggestions in the URL bar.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Printing", "Key": "PrintingEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables the browser print function.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Disable Default Browser Prompt", "Key": "DefaultBrowserSettingEnabled", "Value": False, "Type": "bool", "ToolTip": "Stops Brave from asking to be the default browser.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Developer Tools", "Key": "DeveloperToolsAvailability", "Value": 2, "Type": "int", "ToolTip": "Blocks developer tools (F12 / Inspect Element) and may break Brave full-page screenshots.\n\nSuggested Settings for Privacy: Unticked | Security: Ticked"},
        {"Name": "Disable Brave Playlist", "Key": "BravePlaylistEnabled", "Value": False, "Type": "bool", "ToolTip": "Removes the Brave Playlist media feature.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Enable Memory Saver", "Key": "HighEfficiencyModeEnabled", "Value": True, "Type": "bool", "ToolTip": "Forces Chromium High Efficiency Mode on to aggressively save RAM.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Force Hardware Acceleration", "Key": "HardwareAccelerationModeEnabled_Force", "RealKey": "HardwareAccelerationModeEnabled", "Value": True, "Type": "bool", "ToolTip": "Pins the default hardware acceleration on so it can't drift.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Disable Hardware Acceleration", "Key": "HardwareAccelerationModeEnabled_Disable", "RealKey": "HardwareAccelerationModeEnabled", "Value": False, "Type": "bool", "ToolTip": "Troubleshooting setting to turn off GPU acceleration. Fixes driver faults, screen-sharing bugs, and YouTube playback crashes.\n\nSuggested Settings for Privacy: Ticked | Security: Unticked"},
        {"Name": "Disable Media Router (Cast)", "Key": "EnableMediaRouter", "Value": False, "Type": "bool", "ToolTip": "Disables Chromecast casting support.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
    ]

    access_features = [
        {'Name': 'Disable XSLT', 'Key': 'XSLTEnabled', 'Value': False, 'Type': 'bool', 'ToolTip': 'Disables legacy XML transforms; some RSS feeds or sitemaps may display unstyled.'},
        {'Name': 'Disable JavaScript Optimization', 'Key': 'DefaultJavaScriptOptimizerSetting', 'Value': 2, 'Type': 'int', 'ToolTip': 'Hardens the JavaScript engine at the cost of slower script-heavy sites.'},
        {'Name': 'Force Site Isolation', 'Key': 'SitePerProcess', 'Value': True, 'Type': 'bool', 'ToolTip': 'Locks desktop site isolation on. Restart Brave.'},
        {'Name': 'Isolate Origins', 'Key': 'OriginKeyedProcessesEnabled', 'Value': True, 'Type': 'bool', 'ToolTip': 'Separates most origins into processes; can increase RAM use. Restart Brave.'},
        {'Name': 'Disable Google Image Descriptions', 'Key': 'AccessibilityImageLabelsEnabled', 'Value': False, 'Type': 'bool', 'ToolTip': 'Disables server-generated image descriptions for screen-reader users.'},
        {'Name': 'Block Command-Line Extensions', 'Key': 'ExtensionInstallTypeBlocklist', 'Value': ['command_line'], 'Type': 'array', 'ToolTip': 'Blocks --load-extension after restart, not --disable-extensions-except. Can break test shortcuts.'},
        {'Name': 'Force Strict YouTube Restricted Mode', 'Key': 'ForceYouTubeRestrict', 'Value': 2, 'Type': 'int', 'ToolTip': 'Enforces Strict Restricted Mode on YouTube.'},
        {'Name': 'Block Safe Browsing Bypass', 'Key': 'DisableSafeBrowsingProceedAnyway', 'Value': True, 'Type': 'bool', 'ToolTip': 'Prevents clicking through Safe Browsing warnings.'},
        {'Name': 'Block Certificate Warning Bypass', 'Key': 'SSLErrorOverrideAllowed', 'Value': False, 'Type': 'bool', 'ToolTip': 'Prevents clicking through certificate errors.'},
        {'Name': 'Prevent Deleting History', 'Key': 'AllowDeletingBrowserHistory', 'Value': False, 'Type': 'bool', 'ToolTip': 'Disables user-initiated history deletion; history is still recorded.'},
        {'Name': 'Block Local Network Access', 'Key': 'LocalNetworkAccessBlockedForUrls', 'Value': ['*'], 'Type': 'array', 'ToolTip': 'Blocks local network requests from matching origins subject to higher-priority rules. Can break casting and local integrations.'},
        {'Name': 'Block Microphone Access', 'Key': 'AudioCaptureAllowed', 'Value': False, 'Type': 'bool', 'ToolTip': 'Blocks microphone requests except where an explicit capture allowlist applies.'},
        {'Name': 'Block Camera Access', 'Key': 'VideoCaptureAllowed', 'Value': False, 'Type': 'bool', 'ToolTip': 'Blocks camera requests except where an explicit capture allowlist applies.'},
        {'Name': 'Remove Always Allow for External Apps', 'Key': 'ExternalProtocolDialogShowAlwaysOpenCheckbox', 'Value': False, 'Type': 'bool', 'ToolTip': 'Removes the Always Allow checkbox from external app launch prompts.'},
        {"Name": "Disable Guest Mode", "Key": "BrowserGuestModeEnabled", "Value": False, "Type": "bool", "ToolTip": "Disables the guest profile escape hatch.\n\nSuggested Settings for Privacy: Unticked | Security: Ticked"},
        {"Name": "Block All Extensions", "Key": "ExtensionInstallBlocklist", "Value": ["*"], "Type": "array", "ToolTip": "Completely blocks all extension installations.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Block Sideloaded Extensions", "Key": "BlockExternalExtensions", "Value": True, "Type": "bool", "ToolTip": "Blocks silent extension installs while leaving user-chosen extensions working.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Force Google SafeSearch", "Key": "ForceGoogleSafeSearch", "Value": True, "Type": "bool", "ToolTip": "Filters explicit search results.\n\nSuggested Settings for Privacy: Unticked | Security: Ticked"},
        {"Name": "Force Incognito Mode", "Key": "IncognitoModeAvailability", "Value": 2, "Type": "int", "ToolTip": "Forces the browser to always open in Incognito Mode.\n\nSuggested Settings for Privacy: Unticked | Security: Unticked"},
        {"Name": "Block Remote Debugging", "Key": "RemoteDebuggingAllowed", "Value": False, "Type": "bool", "ToolTip": "Stops the --remote-debugging-port cookie theft vector.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
        {"Name": "Require HTTPS for Basic Auth", "Key": "BasicAuthOverHttpEnabled", "Value": False, "Type": "bool", "ToolTip": "Stops base64 credentials from going out over cleartext HTTP.\n\nSuggested Settings for Privacy: Ticked | Security: Ticked"},
    ]

    permission_settings = [
        {"Name": "Location", "Key": "DefaultGeolocationSetting", "Options": ["Not Set", "Ask", "Block", "Allow"], "ToolTip": "Allows sites to request your physical location.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Notifications", "Key": "DefaultNotificationsSetting", "Options": ["Not Set", "Block", "Allow"], "ToolTip": "Allows sites to send you native desktop push notifications.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "JavaScript", "Key": "DefaultJavaScriptSetting", "Options": ["Not Set", "Allow", "Block"], "ToolTip": "Allows sites to run interactive scripts. Blocking this breaks almost all websites.\n\nSuggested Settings for Privacy: Allow | Security: Allow"},
        {"Name": "Images", "Key": "DefaultImagesSetting", "Options": ["Not Set", "Allow", "Block"], "ToolTip": "Allows sites to load and display images.\n\nSuggested Settings for Privacy: Not Set | Security: Not Set"},
        {"Name": "Pop-ups and Redirects", "Key": "DefaultPopupsSetting", "Options": ["Not Set", "Block", "Allow"], "ToolTip": "Allows sites to open new windows or redirect you without your input.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "USB Devices", "Key": "DefaultWebUsbGuardSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to request direct connection to your plugged-in USB devices.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Serial Ports", "Key": "DefaultSerialGuardSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to request connection to hardware via serial ports.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "HID Devices", "Key": "DefaultWebHidGuardSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to request access to Human Interface Devices (e.g. controllers).\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "File Editing", "Key": "DefaultFileSystemReadGuardSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to read and save files directly to your local file system.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Clipboard", "Key": "DefaultClipboardSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to read text and images copied to your clipboard.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Window Management", "Key": "DefaultWindowManagementSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to open windows on specific monitors or in fullscreen.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Local Fonts", "Key": "DefaultLocalFontsSetting", "Options": ["Not Set", "Ask", "Block"], "ToolTip": "Allows sites to fingerprint your device based on locally installed fonts.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Payment Handlers", "Key": "PaymentMethodQueryEnabled", "Options": ["Not Set", "Block", "Allow"], "ToolTip": "Block hides saved payment capability: canMakePayment returns true; hasEnrolledInstrument returns false.\n\nSuggested Settings for Privacy: Block | Security: Block"},
        {"Name": "Motion Sensors", "Key": "DefaultSensorsSetting", "Options": ["Not Set", "Block", "Allow"], "ToolTip": "Allows sites to access device orientation and motion sensors.\n\nSuggested Settings for Privacy: Block | Security: Block"},
    ]

    ALL_FEATURES = telemetry_features + privacy_features + brave_features + perf_features + access_features

    # Names earlier SlimBrave releases wrote that Brave does not read (wrong or deprecated
    # policy names), mapped to the current feature key and the value SlimBrave used to write.
    LEGACY_FEATURE_NAMES = {
        "BraveDeAMPEnabled": ("BraveDeAmpEnabled", True),
        "BraveLocalAiEnabled": ("BraveLocalAIEnabled", False),
        "BraveEmailAliasesEnabled": ("EmailAliasesEnabled", False),
        "BraveTrackersStrippingEnabled": ("BraveTrackingQueryParametersFilteringEnabled", True),
        "GlobalPrivacyControlEnabled": ("BraveGlobalPrivacyControlEnabled", True),
        "ReduceAcceptLanguage": ("BraveReduceLanguageEnabled", True),
        "SafeBrowsingProceedAnywayDisabled": ("DisableSafeBrowsingProceedAnyway", True),
        "DeveloperToolsDisabled": ("DeveloperToolsAvailability", True),
    }
    LEGACY_PERMISSION_NAMES = {"DefaultWindowPlacementSetting": "DefaultWindowManagementSetting"}

    def resolve_legacy_key(key):
        if key in LEGACY_FEATURE_NAMES:
            return LEGACY_FEATURE_NAMES[key][0]
        return LEGACY_PERMISSION_NAMES.get(key, key)

    def find_legacy_policies(raw):
        """Map old-name policies in a raw policy dict to the current settings they meant."""
        found = {}
        if not isinstance(raw, dict):
            return found
        for old, (new, value) in LEGACY_FEATURE_NAMES.items():
            if old in raw and coerce_bool(raw[old]) is value:
                found[new] = 1
        for old, new in LEGACY_PERMISSION_NAMES.items():
            try:
                choice = {1: "Allow", 2: "Block", 3: "Ask"}.get(int(raw.get(old)))
            except (TypeError, ValueError):
                choice = None
            if choice:
                found[new] = choice
        return found

    legacy_policy_hits = {}
    legacy_prompt_shown = [False]
    managed_keys = {feat.get("RealKey", feat["Key"]) for feat in ALL_FEATURES}
    managed_keys.update({perm["Key"] for perm in permission_settings})
    managed_keys.update({
        "DefaultFileSystemWriteGuardSetting", "SafeBrowsingProtectionLevel", 
        "DnsOverHttpsMode", "DnsOverHttpsTemplates", "BraveShieldsDisabledForUrls", "BraveShieldsEnabledForUrls"
    })

    BOOL_POLICY_KEYS = {feat.get("RealKey", feat["Key"]) for feat in ALL_FEATURES if feat["Type"] == "bool"}
    STRING_POLICY_KEYS = {feat.get("RealKey", feat["Key"]) for feat in ALL_FEATURES if feat["Type"] == "string"}
    ARRAY_POLICY_KEYS = {feat.get("RealKey", feat["Key"]) for feat in ALL_FEATURES if feat["Type"] == "array"}
    INT_POLICY_KEYS = {feat.get("RealKey", feat["Key"]) for feat in ALL_FEATURES if feat["Type"] == "int"}
    ARRAY_POLICY_KEYS.update({"BraveShieldsDisabledForUrls", "BraveShieldsEnabledForUrls"})

    CONTENT_SETTING_KEYS = {
        "DefaultGeolocationSetting", "DefaultVideoCaptureSetting", "DefaultAudioCaptureSetting",
        "DefaultNotificationsSetting", "DefaultJavaScriptSetting", "DefaultImagesSetting",
        "DefaultPopupsSetting", "DefaultWebUsbGuardSetting", "DefaultSerialGuardSetting",
        "DefaultWebHidGuardSetting", "DefaultFileSystemReadGuardSetting", "DefaultFileSystemWriteGuardSetting",
        "DefaultClipboardSetting", "DefaultWindowManagementSetting", "DefaultLocalFontsSetting",
        "DefaultSensorsSetting",
    }

    root = tk.Tk()
    root.title("SlimBrave - Revived v1.2.2 (macOS)")
    root.geometry("1100x600")
    root.minsize(980, 450)
    root.configure(bg="#191919")

    transparent_gif = "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    icon_img = tk.PhotoImage(master=root, data=base64.b64decode(transparent_gif))
    root.iconphoto(False, icon_img)

    class ToolTip:
        def __init__(self, widget, text):
            self.widget = widget
            self.text = text
            self.tooltip_window = None
            self.show_id = None
            self.widget.bind("<Enter>", self.on_enter)
            self.widget.bind("<Leave>", self.on_leave)

        def on_enter(self, event=None):
            if self.show_id:
                self.widget.after_cancel(self.show_id)
            self.show_id = self.widget.after(800, self.show)

        def on_leave(self, event=None):
            if self.show_id:
                self.widget.after_cancel(self.show_id)
                self.show_id = None
            self.hide()

        def show(self):
            if not self.text or self.tooltip_window:
                return
            x = self.widget.winfo_rootx() + 25
            y = self.widget.winfo_rooty() + 25
            self.tooltip_window = tw = tk.Toplevel(self.widget)
            tw.wm_overrideredirect(True)
            tw.wm_geometry(f"+{x}+{y}")
            label = tk.Label(
                tw, text=self.text, justify="left", background="#2d2d2d", foreground="white",
                relief="solid", borderwidth=1, font=("sans-serif", 10, "normal"),
                padx=12, pady=8, wraplength=400,
            )
            label.pack(ipadx=1)

        def hide(self):
            if self.tooltip_window:
                self.tooltip_window.destroy()
                self.tooltip_window = None

    def create_tooltip(widget, text):
        return ToolTip(widget, text)

    style = ttk.Style()
    style.theme_use("clam")
    for state, color in {"Retained": "#87CEFA", "Added": "#90EE90",
                         "Removed": "#FF8585", "Neutral": "white"}.items():
        name = f"{state}.TCheckbutton"
        style.configure(name, foreground=color)
        style.map(name, foreground=[("!disabled", color)])

    style.configure("TCheckbutton", background="#232323", foreground="white", font=("sans-serif", 9))
    style.map("TCheckbutton", background=[("active", "#232323")])

    style.configure(
        "Dark.TCombobox", fieldbackground="#161616", background="#161616",
        foreground="white", arrowcolor="white", selectbackground="#333333", selectforeground="white",
    )
    style.map(
        "Dark.TCombobox", fieldbackground=[("readonly", "#161616")],
        background=[("readonly", "#161616")], selectbackground=[("readonly", "#333333")],
        selectforeground=[("readonly", "white")],
    )

    style.configure(
        "Dark.Vertical.TScrollbar", background="#333333", troughcolor="#1a1a1a",
        bordercolor="#1a1a1a", arrowcolor="white", relief="flat",
    )
    style.map("Dark.Vertical.TScrollbar", background=[("active", "#555555")])

    value_colors = {'Neutral': 'white', 'Applied': '#87CEFA', 'Added': '#90EE90', 'Removed': '#FF8585'}
    for state, color in value_colors.items():
        name = f"{state}.Dark.TCombobox"
        style.configure(name, foreground=color)
        style.map(name, foreground=[("!disabled", color)],
                  selectforeground=[("!disabled", color)])

    button_padding = (15, 8)
    button_styles = {
        "Preset.TButton": "#E65100", "Export.TButton": "#0D47A1", "Import.TButton": "#1976D2",
        "Reload.TButton": "#F57F17", "Apply.TButton": "#2E7D32", "Reset.TButton": "#C62828"
    }
    active_styles = {
        "Preset.TButton": "#BF360C", "Export.TButton": "#0A3D91", "Import.TButton": "#1565C0",
        "Reload.TButton": "#E65100", "Apply.TButton": "#1B5E20", "Reset.TButton": "#B71C1C"
    }

    for sty, color in button_styles.items():
        style.configure(
            sty, background=color, foreground="white",
            font=("sans-serif", 9 if sty != "Preset.TButton" else 10, "bold"),
            borderwidth=0, relief="flat", padding=button_padding,
        )
        style.map(sty, background=[("active", active_styles[sty])], foreground=[("active", "white")])

    global_is_dirty = False
    suspend_dirty_tracking = False
    baseline_state = ""
    all_feature_vars = {}
    feature_widgets = {}
    value_markers = {}
    preset_preview = None

    def refresh_preset_colors(*_):
        if suspend_dirty_tracking:
            return
        applied = frozenset(json.loads(baseline_state or "{}").get("Features", ()))
        for key, widget in feature_widgets.items():
            widget, marker, reason_tip = widget
            checked = bool(all_feature_vars[key].get())
            selected = preset_preview[1] if preset_preview is not None else None
            was_enabled = key in applied
            preset_enabled = key in selected if selected is not None else was_enabled
            if selected is None and checked == was_enabled:
                reason_tip.on_leave()
                marker.configure(text=" ")
                reason_tip.text = ""
                widget.configure(style="Retained.TCheckbutton" if checked else "Neutral.TCheckbutton")
                continue
            state = ("Retained" if was_enabled else "Added") if checked else (
                "Removed" if was_enabled or preset_enabled else "Neutral")
            widget.configure(style=f"{state}.TCheckbutton")
            current = "Enabled" if was_enabled else "Disabled"
            target = "enabled" if preset_enabled else "disabled"
            action = "Kept" if was_enabled == preset_enabled else "Changed to"
            reason = f"{current} on your current configuration."
            if selected is not None:
                reason = f"{current} on your current configuration, {action} {target} by this preset."
            if selected is None or checked != preset_enabled:
                staged = "enabled" if checked else "disabled"
                reason += f"\nYour unsaved selection: {staged}."
            color = {"Retained": "#87CEFA", "Added": "#90EE90", "Removed": "#FF8585", "Neutral": "white"}[state]
            if reason_tip.text != reason:
                reason_tip.on_leave()
                reason_tip.text = reason
            marker.configure(fg=color)
            marker.configure(text="(?)")

        refresh_value_markers()

    def register_value_marker(parent, key, variable, control, label, field=None):
        marker = tk.Label(parent, text=" ", width=3, bg="#232323", font=("sans-serif", 9))
        marker.pack(side="right", before=label, padx=(8, 2))
        value_markers[key] = (marker, create_tooltip(marker, ""), variable, control, label, field)
        variable.trace_add("write", refresh_value_markers)

    def refresh_value_markers(*_):
        if suspend_dirty_tracking:
            return
        applied = json.loads(baseline_state or "{}")
        for key, (marker, tip, variable, control, label, field) in value_markers.items():
            unset = "(Blank)" if field == "DnsTemplate" else "Not Set"

            def normalized(value):
                return value.strip() or unset

            before = normalized(applied.get(field, "") if field else
                                applied.get("Permissions", {}).get(key, ""))
            staged = normalized(variable.get())
            if before == staged:
                state = "Neutral" if staged == unset else "Applied"
            else:
                state = "Removed" if (staged == unset or (field == "DnsMode" and staged == "Off")) else "Added"
            color = value_colors[state]
            label.configure(fg=color)
            if field == "DnsTemplate":
                control.configure(fg=color, selectforeground=color)
            else:
                control.configure(style=f"{state}.Dark.TCombobox")
            if preset_preview is None and staged == before:
                tip.on_leave()
                marker.configure(text=" ")
                tip.text = ""
                continue
            reason = f"Current configuration: {before}."
            target = before
            if preset_preview is not None:
                _, _, preset = preset_preview
                _, permissions, safe_browsing, dns_mode = preset
                target = normalized({"SafeBrowsing": safe_browsing, "DnsMode": dns_mode,
                                     "DnsTemplate": FAMILY_DOH if dns_mode == "Secure" else ""}[field]
                                    if field else permissions.get(key, ""))
                reason = (f"Current configuration: {before}.\n"
                          + (f"Kept as {target} by this preset." if before == target
                             else f"Changed to {target} by this preset."))
            if preset_preview is None or staged != target:
                reason += f"\nYour unsaved selection: {staged}."
            if tip.text != reason:
                tip.on_leave()
                tip.text = reason
            marker.configure(fg=color)
            marker.configure(text="(?)")

    all_perm_vars = {}
    
    global HAS_PROMPTED_CLEANUP
    HAS_PROMPTED_CLEANUP = False

    status_var = tk.StringVar(value="Ready.")
    save_status_var = tk.StringVar(value="Unmanaged ❌")

    channels_dict = {
        "Release": {"Domain": "com.brave.Browser", "App": "Brave Browser", "Dir": "Brave-Browser"},
        "Beta": {"Domain": "com.brave.Browser.beta", "App": "Brave Browser Beta", "Dir": "Brave-Browser-Beta"},
        "Dev": {"Domain": "com.brave.Browser.dev", "App": "Brave Browser Dev", "Dir": "Brave-Browser-Dev"},
        "Nightly": {"Domain": "com.brave.Browser.nightly", "App": "Brave Browser Nightly", "Dir": "Brave-Browser-Nightly"}
    }
    installed_channels = {}
    for name, info in channels_dict.items():
        if os.path.exists(f"/Applications/{info['App']}.app") or os.path.exists(os.path.expanduser(f"~/Applications/{info['App']}.app")):
            installed_channels[name] = info
    
    if not installed_channels:
        installed_channels["Release"] = channels_dict["Release"]

    current_channel_info = list(installed_channels.values())[0]
    update_paths_for_channel(current_channel_info)

    def is_profile_installed():
        try:
            profile_id = f"com.slimbrave.profile.{DOMAIN}"
            res1 = subprocess.run(["/usr/bin/profiles", "list"], capture_output=True, text=True)
            if profile_id in res1.stdout:
                return True
            res2 = subprocess.run(["/usr/bin/profiles", "list", "-output", "stdout-xml", "-type", "configuration"], capture_output=True, text=True)
            if profile_id in res2.stdout:
                return True
            res3 = subprocess.run(["/usr/sbin/system_profiler", "SPConfigurationProfileDataType"], capture_output=True, text=True)
            if profile_id in res3.stdout:
                return True
            return False
        except Exception:
            return False

    def set_status(msg):
        status_var.set(msg)
        write_log(msg)
        root.update_idletasks()

    def set_dirty_state(is_dirty):
        nonlocal global_is_dirty
        if suspend_dirty_tracking:
            return
        global_is_dirty = is_dirty
        if is_dirty:
            save_status_var.set("UnSaved ⚠️")
            save_status_label.config(fg="#FFD700")
        else:
            if is_profile_installed():
                save_status_var.set("Profile Active ✅")
                save_status_label.config(fg="#90EE90")
            else:
                save_status_var.set("Unmanaged ❌")
                save_status_label.config(fg="#aaaaaa")

    def get_ui_snapshot():
        return {
            "Features": [key for key, var in all_feature_vars.items() if var.get() == 1],
            "Permissions": {key: var.get() for key, var in all_perm_vars.items() if var.get() != "Not Set"},
            "SafeBrowsing": sb_var.get(),
            "DnsMode": dns_var.get(),
            "DnsTemplate": dns_tpl_var.get()
        }

    def update_baseline():
        nonlocal baseline_state, preset_preview
        baseline_state = json.dumps(get_ui_snapshot(), sort_keys=True)
        preset_preview = None
        refresh_preset_colors()

    colour_legend = "red = disabled setting, green = enabled setting, blue = unchanged setting"

    def check_dirty_state(*args):
        if suspend_dirty_tracking:
            return
        current_json = json.dumps(get_ui_snapshot(), sort_keys=True)
        dirty = current_json != baseline_state
        set_dirty_state(dirty)
        if preset_preview is not None:
            status_var.set(f"{preset_var.get()} preview: {colour_legend}. Apply to generate a profile.")
        elif dirty:
            status_var.set(f"Unsaved changes: {colour_legend}. Apply to generate a profile.")
        elif status_var.get().startswith("Unsaved changes:"):
            status_var.set("No unsaved changes.")

    def save_current_state():
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(get_ui_snapshot(), f, indent=4)
            write_log(f"State Saved \u2705 to {STATE_FILE}")
        except Exception as e:
            write_log(f"State save failed: {e}")

    def run_cmd(cmd, check=False):
        return subprocess.run(cmd, capture_output=True, text=True, check=check)

    def coerce_bool(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return bool(value)
        if isinstance(value, str):
            s = value.strip().lower()
            if s in {"1", "true", "yes", "on"}:
                return True
            if s in {"0", "false", "no", "off"}:
                return False
        return None

    class ProgressDialog:
        def __init__(self, parent, title="Working"):
            self.top = tk.Toplevel(parent)
            self.top.title(title)
            self.top.transient(parent)
            self.top.grab_set()
            self.top.configure(bg="#1f1f1f")
            self.top.geometry("820x500")
            self.top.minsize(760, 430)
            self.top.iconphoto(False, icon_img)
            self.msg_var = tk.StringVar(value="Starting...")
            self.pb_var = tk.DoubleVar(value=0)

            outer = tk.Frame(self.top, bg="#1f1f1f")
            outer.pack(fill="both", expand=True, padx=12, pady=12)
            tk.Label(outer, text=title, bg="#1f1f1f", fg="#87CEFA", font=("sans-serif", 13, "bold")).pack(anchor="w", pady=(0, 8))
            tk.Label(outer, textvariable=self.msg_var, bg="#1f1f1f", fg="white", anchor="w", justify="left", font=("sans-serif", 10)).pack(fill="x", pady=(0, 8))

            self.pb = ttk.Progressbar(outer, orient="horizontal", mode="determinate", maximum=100, variable=self.pb_var)
            self.pb.pack(fill="x", pady=(0, 10))

            log_frame = tk.Frame(outer, bg="#1f1f1f")
            log_frame.pack(fill="both", expand=True)

            sb = tk.Scrollbar(log_frame)
            sb.pack(side="right", fill="y")
            self.text = tk.Text(log_frame, wrap="word", bg="#101010", fg="#dcdcdc", insertbackground="white", relief="flat", yscrollcommand=sb.set)
            self.text.pack(side="left", fill="both", expand=True)
            sb.config(command=self.text.yview)

            btns = tk.Frame(outer, bg="#1f1f1f")
            btns.pack(fill="x", pady=(10, 0))
            self.close_btn = tk.Button(btns, text="OK", state="disabled", command=self.top.destroy, width=10)
            self.close_btn.pack(side="right")
            self.top.update_idletasks()

        def step(self, percent, message):
            self.pb_var.set(percent)
            self.msg_var.set(message)
            self.log(message)
            self.top.update_idletasks()

        def log(self, message):
            timestamp = datetime.datetime.now().strftime("%H:%M:%S")
            self.text.insert("end", f"[{timestamp}] {message}\n")
            self.text.see("end")
            self.top.update_idletasks()

        def finish(self, message):
            self.step(100, message)
            self.close_btn.config(state="normal")

    def show_text_report(title, lines):
        win = tk.Toplevel(root)
        win.title(title)
        win.transient(root)
        win.grab_set()
        win.configure(bg="#1f1f1f")
        win.geometry("860x560")
        win.minsize(780, 460)
        win.iconphoto(False, icon_img)

        outer = tk.Frame(win, bg="#1f1f1f")
        outer.pack(fill="both", expand=True, padx=12, pady=12)
        tk.Label(outer, text=title, bg="#1f1f1f", fg="#87CEFA", font=("sans-serif", 13, "bold")).pack(anchor="w", pady=(0, 8))

        frame = tk.Frame(outer, bg="#1f1f1f")
        frame.pack(fill="both", expand=True)
        sb = tk.Scrollbar(frame)
        sb.pack(side="right", fill="y")
        txt = tk.Text(frame, wrap="word", bg="#101010", fg="#dcdcdc", insertbackground="white", relief="flat", yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.config(command=txt.yview)

        txt.insert("1.0", "\n".join(lines))
        txt.configure(state="disabled")

        tk.Button(outer, text="OK", command=win.destroy, width=10).pack(side="right", pady=(10, 0))
        win.update_idletasks()

    def choose_reset_mode():
        result = {"value": None}
        win = tk.Toplevel(root)
        win.title("Reset")
        win.transient(root)
        win.grab_set()
        win.configure(bg="#1f1f1f")
        win.geometry("520x280")
        win.minsize(480, 260)
        win.iconphoto(False, icon_img)

        outer = tk.Frame(win, bg="#1f1f1f")
        outer.pack(fill="both", expand=True, padx=18, pady=16)

        tk.Label(outer, text="Choose reset mode", bg="#1f1f1f", fg="#87CEFA", font=("sans-serif", 13, "bold")).pack(anchor="w", pady=(0, 10))

        msg = (
            "Light Reset\n"
            "Removes SlimBrave settings and clears Brave runtime caches.\n"
            "Keeps your current Brave profile.\n\n"
            "Hard Reset\n"
            "DESTRUCTIVE: Moves your current Brave profile to a backup folder\n"
            "and forces Brave to create a fresh profile on next launch."
        )
        tk.Label(outer, text=msg, bg="#1f1f1f", fg="white", justify="left", anchor="w", font=("sans-serif", 10)).pack(fill="x", pady=(0, 18))

        btns = tk.Frame(outer, bg="#1f1f1f")
        btns.pack(side="bottom", fill="x")

        def pick(value):
            result["value"] = value
            win.destroy()

        tk.Button(btns, text="Light Reset", command=lambda: pick("light"), width=12).pack(side="left")
        tk.Button(btns, text="Hard Reset", command=lambda: pick("hard"), width=12).pack(side="left", padx=8)
        tk.Button(btns, text="Cancel", command=lambda: pick(None), width=10).pack(side="right")

        win.protocol("WM_DELETE_WINDOW", lambda: pick(None))
        win.wait_window()
        return result["value"]

    def plist_load_any(path):
        with open(path, "rb") as f:
            return plistlib.load(f)

    def defaults_export_domain_dict():
        fd, temp_path = tempfile.mkstemp(prefix="slimbrave-domain-", suffix=".plist")
        os.close(fd)
        try:
            res = run_cmd(["/usr/bin/defaults", "export", DOMAIN, temp_path])
            if res.returncode != 0:
                return {}
            data = plist_load_any(temp_path)
            return data if isinstance(data, dict) else {}
        finally:
            try:
                os.remove(temp_path)
            except OSError:
                pass

    def sanitize_managed_payload(raw_payload):
        cleaned = {}
        warnings = []

        if not isinstance(raw_payload, dict):
            return {}, ["Payload was not a dictionary."]

        for key, value in raw_payload.items():
            if key not in managed_keys:
                continue

            if key in BOOL_POLICY_KEYS:
                b = coerce_bool(value)
                if b is None:
                    warnings.append(f"Skipped {key}: expected bool")
                    continue
                cleaned[key] = b
                continue

            if key in STRING_POLICY_KEYS:
                cleaned[key] = str(value)
                continue

            if key in ARRAY_POLICY_KEYS:
                if isinstance(value, list):
                    cleaned[key] = [str(x) for x in value]
                else:
                    warnings.append(f"Skipped {key}: expected array")
                continue

            if key in INT_POLICY_KEYS:
                try:
                    cleaned[key] = int(value)
                except Exception:
                    warnings.append(f"Skipped {key}: expected int")
                continue

            if key in CONTENT_SETTING_KEYS:
                try:
                    iv = int(value)
                    if iv in (1, 2, 3):
                        cleaned[key] = iv
                    else:
                        warnings.append(f"Skipped {key}: invalid value {iv}")
                except Exception:
                    warnings.append(f"Skipped {key}: invalid value")
                continue

            if key == "PaymentMethodQueryEnabled":
                b = coerce_bool(value)
                if b is None:
                    try:
                        b = bool(int(value))
                    except Exception:
                        b = None
                if b is None:
                    warnings.append(f"Skipped {key}: invalid value")
                else:
                    cleaned[key] = b
                continue

            if key == "SafeBrowsingProtectionLevel":
                try:
                    iv = int(value)
                    if iv in (0, 1):
                        cleaned[key] = iv
                    else:
                        warnings.append(f"Skipped {key}: invalid value {iv}")
                except Exception:
                    warnings.append(f"Skipped {key}: invalid value")
                continue

            if key == "DnsOverHttpsMode":
                s = str(value).strip().lower()
                if s in {"automatic", "off", "secure"}:
                    cleaned[key] = s
                else:
                    warnings.append(f"Skipped {key}: invalid value")
                continue
            
            if key == "DnsOverHttpsTemplates":
                cleaned[key] = str(value)
                continue

            cleaned[key] = value

        if "DefaultFileSystemReadGuardSetting" in cleaned and "DefaultFileSystemWriteGuardSetting" not in cleaned:
            cleaned["DefaultFileSystemWriteGuardSetting"] = cleaned["DefaultFileSystemReadGuardSetting"]

        if "BraveShieldsDisabledForUrls" in cleaned and "BraveShieldsEnabledForUrls" in cleaned:
            disabled_set = set(cleaned["BraveShieldsDisabledForUrls"])
            enabled_set = set(cleaned["BraveShieldsEnabledForUrls"])
            overlap = disabled_set.intersection(enabled_set)
            if overlap:
                warnings.append("Stripped contradictory URLs found in both Shields Disabled and Enabled policies.")
                cleaned["BraveShieldsDisabledForUrls"] = list(disabled_set - overlap)
                cleaned["BraveShieldsEnabledForUrls"] = list(enabled_set - overlap)

        return cleaned, warnings

    def read_managed_prefs_dict():
        if os.path.exists(USER_MANAGED_PREFS_FILE):
            try:
                data = plist_load_any(USER_MANAGED_PREFS_FILE)
                if isinstance(data, dict):
                    legacy_policy_hits.update(find_legacy_policies(data))
                    cleaned, _ = sanitize_managed_payload(data)
                    return cleaned
            except Exception as e:
                write_log(f"Could not read user managed prefs: {e}")

        if os.path.exists(SYSTEM_MANAGED_PREFS_FILE):
            try:
                data = plist_load_any(SYSTEM_MANAGED_PREFS_FILE)
                if isinstance(data, dict):
                    legacy_policy_hits.update(find_legacy_policies(data))
                    cleaned, _ = sanitize_managed_payload(data)
                    return cleaned
            except Exception as e:
                write_log(f"Could not read system managed prefs: {e}")

        return {}

    def merged_policy_source_for_ui():
        legacy_policy_hits.clear()
        payload = {}
        payload.update(read_managed_prefs_dict())

        legacy = defaults_export_domain_dict()
        if isinstance(legacy, dict):
            for key, value in find_legacy_policies(legacy).items():
                legacy_policy_hits.setdefault(key, value)
            for key in managed_keys:
                if key in legacy and key not in payload:
                    payload[key] = legacy[key]

        payload, _ = sanitize_managed_payload(payload)
        return payload

    def write_mobileconfig(payload):
        PROFILE_IDENTIFIER = f"com.slimbrave.profile.{DOMAIN}"
        profile_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, PROFILE_IDENTIFIER)).upper()
        payload_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{PROFILE_IDENTIFIER}.payload")).upper()
        
        mobileconfig = {
            "PayloadContent": [
                {
                    "PayloadType": "com.apple.ManagedClient.preferences",
                    "PayloadVersion": 1,
                    "PayloadIdentifier": f"{PROFILE_IDENTIFIER}.payload",
                    "PayloadUUID": payload_uuid,
                    "PayloadEnabled": True,
                    "PayloadContent": {
                        DOMAIN: {
                            "Forced": [
                                {
                                    "mcx_preference_settings": payload
                                }
                            ]
                        }
                    }
                }
            ],
            "PayloadDisplayName": f"SlimBrave Policy ({DOMAIN})",
            "PayloadIdentifier": PROFILE_IDENTIFIER,
            "PayloadType": "Configuration",
            "PayloadUUID": profile_uuid,
            "PayloadVersion": 1,
            "PayloadScope": "System"
        }
        
        config_path = os.path.expanduser(f"~/Desktop/SlimBrave-{DOMAIN}.mobileconfig")
        fd, temp_path = tempfile.mkstemp(prefix=".slimbrave-", dir=os.path.dirname(config_path))
        try:
            with os.fdopen(fd, "wb") as f:
                plistlib.dump(mobileconfig, f, fmt=plistlib.FMT_XML)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, config_path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            
        write_log(f"Wrote Configuration Profile: {config_path}")
        return config_path

    def remove_mobileconfig_profile():
        try:
            profile_identifier = f"com.slimbrave.profile.{DOMAIN}"
            res = run_cmd(["/usr/bin/profiles", "remove", "-identifier", profile_identifier, "-forced"])
            return res.returncode == 0
        except Exception:
            return False

    def remove_managed_pref_files():
        # Managed preference files can contain merged settings owned by other profiles.
        return []

    def strip_legacy_policy_keys_from_live_domain():
        domain_data = defaults_export_domain_dict()
        if not isinstance(domain_data, dict) or not domain_data:
            return []

        removed = []
        for key in list(domain_data.keys()):
            if key in managed_keys or key in LEGACY_FEATURE_NAMES or key in LEGACY_PERMISSION_NAMES:
                removed.append(key)
                domain_data.pop(key, None)

        actual_removed = []
        if removed:
            for r_key in removed:
                res = run_cmd(["/usr/bin/defaults", "delete", DOMAIN, r_key])
                if res.returncode == 0:
                    actual_removed.append(r_key)

        return sorted(actual_removed)

    def build_managed_payload_from_ui():
        payload = {}

        for feat in ALL_FEATURES:
            if all_feature_vars[feat["Key"]].get() != 1:
                continue

            actual_key = feat.get("RealKey", feat["Key"])

            if feat["Type"] == "bool":
                payload[actual_key] = bool(feat["Value"])
            elif feat["Type"] == "int":
                payload[actual_key] = int(feat["Value"])
            elif feat["Type"] == "string":
                payload[actual_key] = str(feat["Value"])
            elif feat["Type"] == "array":
                payload[actual_key] = list(feat["Value"])

        for perm in permission_settings:
            sel = all_perm_vars[perm["Key"]].get()
            key = perm["Key"]

            if sel == "Not Set":
                continue

            if key == "PaymentMethodQueryEnabled":
                payload[key] = (sel == "Allow")
                continue

            if sel == "Ask":
                payload[key] = 3
            elif sel == "Block":
                payload[key] = 2
            elif sel == "Allow":
                payload[key] = 1

            if key == "DefaultFileSystemReadGuardSetting":
                payload["DefaultFileSystemWriteGuardSetting"] = payload[key]

        if sb_var.get() == "On":
            payload["SafeBrowsingProtectionLevel"] = 1
        elif sb_var.get() == "Off":
            payload["SafeBrowsingProtectionLevel"] = 0

        dns_mode = dns_var.get()
        if dns_mode == "Automatic":
            payload["DnsOverHttpsMode"] = "automatic"
        elif dns_mode == "Off":
            payload["DnsOverHttpsMode"] = "off"
        elif dns_mode == "Secure":
            payload["DnsOverHttpsMode"] = "secure"
        elif dns_mode == "Custom":
            payload["DnsOverHttpsMode"] = "secure"

        tpl = dns_tpl_var.get().strip()
        if tpl and dns_mode in ["Automatic", "Secure", "Custom"]:
            payload["DnsOverHttpsTemplates"] = tpl

        return payload

    def apply_payload_to_ui(payload):
        nonlocal suspend_dirty_tracking
        suspend_dirty_tracking = True

        for var in all_feature_vars.values():
            var.set(0)
        for var in all_perm_vars.values():
            var.set("Not Set")
        sb_var.set("")
        dns_var.set("")
        dns_tpl_var.set("")

        for feat in ALL_FEATURES:
            key = feat["Key"]
            actual_key = feat.get("RealKey", key)
            if actual_key not in payload:
                continue

            value = payload[actual_key]
            if feat["Type"] == "array":
                if value == feat["Value"]:
                    all_feature_vars[key].set(1)
            elif feat["Type"] == "bool":
                if coerce_bool(value) == bool(feat["Value"]):
                    all_feature_vars[key].set(1)
            elif feat["Type"] == "int":
                try:
                    if int(value) == int(feat["Value"]):
                        all_feature_vars[key].set(1)
                except Exception:
                    pass
            elif feat["Type"] == "string":
                if str(value) == str(feat["Value"]):
                    all_feature_vars[key].set(1)

        for perm in permission_settings:
            key = perm["Key"]
            if key not in payload:
                continue

            if key == "PaymentMethodQueryEnabled":
                b = coerce_bool(payload[key])
                if b is True:
                    all_perm_vars[key].set("Allow")
                elif b is False:
                    all_perm_vars[key].set("Block")
                continue

            try:
                iv = int(payload[key])
            except Exception:
                continue

            if iv == 3:
                all_perm_vars[key].set("Ask")
            elif iv == 2:
                all_perm_vars[key].set("Block")
            elif iv == 1:
                all_perm_vars[key].set("Allow")

        if "SafeBrowsingProtectionLevel" in payload:
            try:
                sbv = int(payload["SafeBrowsingProtectionLevel"])
                if sbv == 1:
                    sb_var.set("On")
                elif sbv == 0:
                    sb_var.set("Off")
            except Exception:
                pass

        if "DnsOverHttpsMode" in payload:
            d = str(payload["DnsOverHttpsMode"]).strip().lower()
            if d == "automatic":
                dns_var.set("Automatic")
            elif d == "off":
                dns_var.set("Off")
            elif d == "secure":
                if payload.get("DnsOverHttpsTemplates"):
                    dns_var.set("Custom")
                else:
                    dns_var.set("Secure")

        if "DnsOverHttpsTemplates" in payload:
            dns_tpl_var.set(str(payload["DnsOverHttpsTemplates"]))

        suspend_dirty_tracking = False
        update_baseline()
        check_dirty_state()
        
    def apply_json_state_to_ui(data):
        nonlocal suspend_dirty_tracking
        suspend_dirty_tracking = True

        for var in all_feature_vars.values():
            var.set(0)
        for var in all_perm_vars.values():
            var.set("Not Set")
        sb_var.set("")
        dns_var.set("Automatic")
        dns_tpl_var.set("")

        for key in data.get("Features", []):
            key = resolve_legacy_key(key)
            if key in all_feature_vars:
                all_feature_vars[key].set(1)

        for key, val in data.get("Permissions", {}).items():
            key = resolve_legacy_key(key)
            if key in all_perm_vars:
                all_perm_vars[key].set(val)

        if "SafeBrowsing" in data:
            sb_var.set(data["SafeBrowsing"])
        if "DnsMode" in data:
            dns_var.set(data["DnsMode"])
        if "DnsTemplate" in data:
            dns_tpl_var.set(data["DnsTemplate"])

        suspend_dirty_tracking = False
        check_dirty_state()

    def prompt_legacy_cleanup():
        ans = messagebox.askyesno(
            "Legacy Configurations Detected",
            "SlimBrave detected old legacy plist configurations on your system.\n\n"
            "Because you are now utilizing the modern Configuration Profile standard, these old files can cause conflicts and prevent Brave from applying your policies properly.\n\n"
            "Would you like SlimBrave to safely clean up these deprecated files now?"
        )
        if ans:
            removed_files = remove_managed_pref_files()
            removed_keys = strip_legacy_policy_keys_from_live_domain()
            flush_pref_cache()
            
            msg = "Cleanup successful!\n\n"
            if removed_files:
                msg += f"Policy files removed: {len(removed_files)}\n"
            if removed_keys:
                msg += f"Live keys removed: {len(removed_keys)}\n"
            if not removed_files and not removed_keys:
                msg += "No conflicting files were actually found during the sweep."
                
            messagebox.showinfo("Cleanup Complete", msg.strip())
            reload_ui_from_registry()

    def stage_legacy_policies():
        # Settings written under an old policy name are not enforced by Brave. Stage them
        # under the current name as unsaved changes so the markers flag them and Apply
        # rewrites them.
        staged = 0
        for key, value in legacy_policy_hits.items():
            if key in all_feature_vars:
                if all_feature_vars[key].get() != 1:
                    all_feature_vars[key].set(1)
                    staged += 1
            elif key in all_perm_vars and all_perm_vars[key].get() == "Not Set":
                if value in next(p["Options"] for p in permission_settings if p["Key"] == key):
                    all_perm_vars[key].set(value)
                    staged += 1
        if staged:
            set_status(f"{staged} setting(s) use outdated policy names and are not enforced. Click Apply Settings to re-save them.")
            if not legacy_prompt_shown[0]:
                legacy_prompt_shown[0] = True
                root.after(200, lambda: messagebox.showwarning(
                    "Re-save Your SlimBrave Settings",
                    f"SlimBrave found {staged} setting(s) saved by an older version of SlimBrave under "
                    "policy names Brave does not read, so Brave is not enforcing them.\n\n"
                    "They have been re-selected for you and are marked with (?). "
                    "Click Apply Settings to re-save your configuration, then install the new profile in System Settings when prompted."))

    def reload_ui_from_registry():
        global HAS_PROMPTED_CLEANUP
        
        profile_active = is_profile_installed()
        
        legacy_files = []
        if os.path.exists(USER_MANAGED_PREFS_FILE):
            legacy_files.append(USER_MANAGED_PREFS_FILE)
            
        # The SYSTEM file is only a "legacy" file if there is NO active Configuration Profile managing it.
        # If a profile is active, macOS owns this file and it must not be treated as a legacy cleanup target.
        if not profile_active and os.path.exists(SYSTEM_MANAGED_PREFS_FILE):
            legacy_files.append(SYSTEM_MANAGED_PREFS_FILE)
            
        has_legacy = bool(legacy_files)
        
        if profile_active:
            if has_legacy:
                status = "Settings loaded. (Profile Active, Legacy Plists Found ⚠️)"
            else:
                status = "Settings loaded. (Profile Installed ✅)"
        elif has_legacy:
            status = "Settings loaded. (Legacy Plist Mode ⚠️)"
        else:
            status = "No SlimBrave policies active."

        legacy_policy_hits.clear()
        payload = merged_policy_source_for_ui() if profile_active or has_legacy else {}
        apply_payload_to_ui(payload)

        set_status(status)
        stage_legacy_policies()

        if profile_active and has_legacy and not HAS_PROMPTED_CLEANUP:
            HAS_PROMPTED_CLEANUP = True
            root.after(500, prompt_legacy_cleanup)

    def pgrep_any(pattern):
        res = run_cmd(["pgrep", "-if", pattern])
        return bool(res.stdout.strip())

    def kill_brave_family(progress=None):
        nonlocal current_channel_info
        app_name = current_channel_info["App"]
        patterns = [
            app_name,
            f"{app_name} Helper",
            "Brave Crashpad",
        ]

        try:
            run_cmd(["osascript", "-e", f'tell application "{app_name}" to quit'])
        except Exception:
            pass
        time.sleep(2.0)

        for pat in patterns:
            run_cmd(["pkill", "-TERM", "-if", pat])
        time.sleep(2.0)

        if pgrep_any(app_name):
            for pat in patterns:
                run_cmd(["pkill", "-KILL", "-if", pat])
            time.sleep(1.5)

        still_running = pgrep_any(app_name)
        if progress:
            progress.log(f"{app_name} is still running." if still_running else f"{app_name} is closed.")
        return not still_running

    def flush_pref_cache():
        time.sleep(0.5)

    def clear_brave_runtime_caches():
        paths = [
            BRAVE_CACHE_DIR,
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "Cache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "Code Cache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "GPUCache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "DawnCache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "GrShaderCache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "ShaderCache"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "Service Worker", "CacheStorage"),
            os.path.join(BRAVE_DEFAULT_PROFILE_DIR, "Service Worker", "ScriptCache"),
            os.path.join(BRAVE_USER_DATA_DIR, "Crashpad", "completed"),
            os.path.join(BRAVE_USER_DATA_DIR, "Crashpad", "reports"),
            os.path.join(BRAVE_USER_DATA_DIR, "SingletonLock"),
            os.path.join(BRAVE_USER_DATA_DIR, "SingletonCookie"),
            os.path.join(BRAVE_USER_DATA_DIR, "SingletonSocket"),
        ]

        removed = []
        for path in paths:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
                removed.append(path)
            elif os.path.exists(path):
                try:
                    os.remove(path)
                    removed.append(path)
                except Exception:
                    pass
        return removed

    def quarantine_brave_user_data():
        if not os.path.exists(BRAVE_USER_DATA_DIR):
            os.makedirs(BRAVE_USER_DATA_DIR, exist_ok=True)
            return None

        backup_path = BRAVE_USER_DATA_DIR + f".SlimBraveQuarantine-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
        shutil.move(BRAVE_USER_DATA_DIR, backup_path)
        os.makedirs(BRAVE_USER_DATA_DIR, exist_ok=True)
        return backup_path

    def diagnose_policy_sources():
        lines = []
        user_payload = {}
        system_payload = {}
        legacy_payload = {}

        if os.path.exists(USER_MANAGED_PREFS_FILE):
            try:
                raw = plist_load_any(USER_MANAGED_PREFS_FILE)
                if isinstance(raw, dict):
                    user_payload = raw
            except Exception as e:
                lines.append(f"User policy file read error: {e}")

        if os.path.exists(SYSTEM_MANAGED_PREFS_FILE):
            try:
                raw = plist_load_any(SYSTEM_MANAGED_PREFS_FILE)
                if isinstance(raw, dict):
                    system_payload = raw
            except Exception as e:
                lines.append(f"System policy file read error: {e}")

        try:
            legacy_payload = defaults_export_domain_dict()
        except Exception as e:
            lines.append(f"Live domain read error: {e}")

        user_managed_keys = sorted(k for k in user_payload.keys() if k in managed_keys)
        system_managed_keys = sorted(k for k in system_payload.keys() if k in managed_keys)
        legacy_managed_keys = sorted(k for k in legacy_payload.keys() if k in managed_keys) if isinstance(legacy_payload, dict) else []

        lines.append(f"User policy file: {'found' if os.path.exists(USER_MANAGED_PREFS_FILE) else 'not found'}")
        lines.append(f"System policy file: {'found' if os.path.exists(SYSTEM_MANAGED_PREFS_FILE) else 'not found'}")
        lines.append(f"User policy keys: {len(user_managed_keys)}")
        lines.append(f"System policy keys: {len(system_managed_keys)}")
        lines.append(f"Legacy live-domain keys: {len(legacy_managed_keys)}")

        risky_live_permission_keys = [k for k in legacy_managed_keys if k in CONTENT_SETTING_KEYS or k == "PaymentMethodQueryEnabled"]
        if risky_live_permission_keys:
            lines.append("")
            lines.append("Legacy keys found in live domain:")
            lines.extend([f" - {k}" for k in risky_live_permission_keys])

        for scope_name, payload in (
            ("user policy file", user_payload),
            ("system policy file", system_payload),
            ("live domain", legacy_payload if isinstance(legacy_payload, dict) else {}),
        ):
            if "PaymentMethodQueryEnabled" in payload and not isinstance(payload["PaymentMethodQueryEnabled"], bool):
                lines.append(f"Suspicious type in {scope_name}: PaymentMethodQueryEnabled")

        lines.append(f"Local State: {'found' if os.path.exists(BRAVE_LOCAL_STATE_FILE) else 'not found'}")
        lines.append(f"Default/Preferences: {'found' if os.path.exists(os.path.join(BRAVE_DEFAULT_PROFILE_DIR, 'Preferences')) else 'not found'}")

        return lines

    def check_and_close_brave():
        nonlocal current_channel_info
        app_name = current_channel_info["App"]
        lock_path = os.path.join(BRAVE_USER_DATA_DIR, "SingletonLock")
        
        is_running = False
        if os.path.exists(lock_path) or os.path.islink(lock_path):
            is_running = True
        elif pgrep_any(app_name):
            is_running = True

        if not is_running:
            return True

        ok = messagebox.askokcancel(
            f"Close {app_name}",
            f"{app_name} is open.\n\nClose it now to continue?"
        )
        if not ok:
            set_status("Cancelled.")
            return False

        progress = ProgressDialog(root, f"Closing {app_name}")
        progress.step(20, f"Closing {app_name}...")
        stopped = kill_brave_family(progress)
        if not stopped:
            progress.finish(f"{app_name} is still open.")
            messagebox.showerror("Brave", f"Could not close {app_name}.\n\nPlease close it and try again.")
            return False

        progress.finish(f"{app_name} is closed.")
        return True

    def confirm_hard_reset():
        return messagebox.askyesno(
            "Confirm Hard Reset",
            "Hard Reset is destructive.\n\n"
            "It will move your current Brave profile to a backup folder and Brave will start with a fresh profile on next launch.\n\n"
            "You may lose signed-in sessions, extension state, local settings, and site data in the active profile.\n\n"
            "Continue?"
        )

    def export_settings():
        f = filedialog.asksaveasfilename(defaultextension=".json", initialfile="SlimBraveSettings.json")
        if not f:
            return
        with open(f, "w", encoding="utf-8") as file:
            json.dump(get_ui_snapshot(), file, indent=4)
        set_status("Settings exported.")

    def import_settings():
        f = filedialog.askopenfilename(filetypes=[("JSON files", "*.json")])
        if not f:
            return

        try:
            feature_map = {r["Key"]: r.get("RealKey", r["Key"]) for r in ALL_FEATURES}
            option_map = {r["Key"]: r["Options"] for r in permission_settings}
            # Accept files exported before policy names were corrected.
            for old, (new, _) in LEGACY_FEATURE_NAMES.items():
                if new in feature_map:
                    feature_map[old] = feature_map[new]
            for old, new in LEGACY_PERMISSION_NAMES.items():
                option_map[old] = option_map[new]
            data, notes = read_import(f, feature_map, option_map)
        except (OSError, ValueError, RecursionError) as exc:
            messagebox.showerror("Import failed", str(exc))
            return
        apply_json_state_to_ui(data)
        refresh_preset_colors()
        set_status(f"Settings staged: {colour_legend}. Review before applying.")
        if notes:
            messagebox.showinfo("Import notes", "\n".join(notes[:5]) +
                                (f"\nand {len(notes)-5} more" if len(notes) > 5 else ""))

    def apply_settings():
        dns_mode = dns_var.get()
        try:
            validate_dns(dns_mode, dns_tpl_var.get())
        except ValueError as exc:
            messagebox.showerror("DNS validation failed", str(exc))
            return

        if not check_and_close_brave():
            return

        payload = build_managed_payload_from_ui()
        cleaned_payload, warnings = sanitize_managed_payload(payload)

        progress = ProgressDialog(root, "Apply")
        profile_was_installed = False
        profile_removed = False

        try:
            progress.step(10, "Preparing settings...")
            progress.log(f"Keys selected: {len(cleaned_payload)}")

            progress.step(55, "Generating Configuration Profile...")
            if cleaned_payload:
                config_path = write_mobileconfig(cleaned_payload)
                progress.log(f"Wrote: {config_path}")
                run_cmd(["/usr/bin/open", config_path], check=True)
            else:
                profile_was_installed = is_profile_installed()
                if profile_was_installed:
                    if remove_mobileconfig_profile():
                        progress.log("Configuration Profile natively removed via CLI.")
                        profile_removed = True
                    else:
                        progress.log("Configuration Profile requires manual removal via System Settings.")
                progress.log("No policies selected; check System Settings if manual removal is pending.")

            progress.step(75, "Refreshing macOS cache...")
            flush_pref_cache()

            progress.step(90, "Refreshing app...")
            if not cleaned_payload and (not profile_was_installed or profile_removed):
                reload_ui_from_registry()
            else:
                set_dirty_state(True)

            if warnings:
                progress.log("")
                progress.log("Warnings:")
                for w in warnings:
                    progress.log(f" - {w}")

            progress.finish("SlimBrave Profile Generated!")
            
            if cleaned_payload:
                messagebox.showinfo(
                    "Install SlimBrave Profile",
                    "1. Open System Settings → General → Device Management.\n"
                    "2. Under Downloaded, double-click the new SlimBrave Policy profile.\n"
                    "3. Click Install and confirm replacement if prompted.\n"
                    "4. Back in SlimBrave, click Pull Settings from Brave to verify it.\n\n"
                    "Older macOS: On Ventura or Sonoma, use System Settings → "
                    "Privacy & Security → Profiles. On Monterey or earlier, "
                    "use System Preferences → Profiles."
                )
            else:
                if profile_was_installed and not profile_removed:
                    messagebox.showwarning(
                        "Manual Removal Required",
                        "SlimBrave settings cleared locally, but macOS blocked automatic removal of the active Configuration Profile.\n\n"
                        "Remove it manually in System Settings → General → Device Management (Privacy & Security → Profiles on Ventura or Sonoma): select 'SlimBrave Policy' and click the '-' button."
                    )
                else:
                    messagebox.showinfo("Apply", "SlimBrave settings cleared successfully!")

            set_status("Profile generated. Install it in System Settings, then Pull Settings from Brave." if cleaned_payload else
                       "Remove the profile in System Settings, then Pull Settings from Brave." if profile_was_installed and not profile_removed else
                       "SlimBrave settings cleared successfully.")
        except Exception as e:
            write_log(f"Apply failed: {e}")
            progress.finish("Something Went Wrong, Please Read Logs for More Details")
            set_status("Something Went Wrong, Please Read Logs for More Details")
            messagebox.showerror("Apply", "Something Went Wrong, Please Read Logs for More Details.\n\n" + str(e))

    def do_light_reset():
        progress = ProgressDialog(root, "Light Reset")
        try:
            progress.step(5, "Closing Brave...")
            stopped = kill_brave_family(progress)
            if not stopped:
                raise Exception("Brave could not be closed.")

            progress.step(20, "Checking current settings...")
            diagnosis_lines = diagnose_policy_sources()
            for line in diagnosis_lines:
                progress.log(line)

            progress.step(35, "Removing Configuration Profile (if installed)...")
            profile_installed_initially = is_profile_installed()
            if profile_installed_initially:
                profile_removed = remove_mobileconfig_profile()
                if profile_removed:
                    progress.log("Configuration Profile natively removed via CLI.")
                else:
                    progress.log("Configuration Profile requires manual removal via System Settings.")
            else:
                progress.log("No Configuration Profile detected.")
                profile_removed = True

            progress.step(45, "Removing old legacy policy files...")
            removed_files = remove_managed_pref_files()
            if removed_files:
                for p in removed_files:
                    progress.log(f"Removed: {p}")
            else:
                progress.log("No legacy policy files found.")

            progress.step(60, "Removing old live-domain keys...")
            removed_keys = strip_legacy_policy_keys_from_live_domain()
            progress.log(f"Removed keys: {len(removed_keys)}")
            for k in removed_keys:
                progress.log(f" - {k}")

            progress.step(75, "Refreshing macOS cache...")
            flush_pref_cache()

            progress.step(88, "Clearing Brave caches...")
            cache_removed = clear_brave_runtime_caches()
            progress.log(f"Cache paths cleared: {len(cache_removed)}")
            flush_pref_cache()
            progress.log("macOS preference cache refreshed again.")

            progress.step(96, "Refreshing app...")
            apply_payload_to_ui({})
            save_current_state()
            reload_ui_from_registry()
            set_dirty_state(False)

            report = [
                "Light Reset finished.",
                "",
                "Checks:",
                *diagnosis_lines,
                "",
                f"Legacy files removed: {len(removed_files)}",
                f"Profile CLI removal: {'Success / Not Required' if profile_removed else 'Manual removal required'}",
                f"Old live-domain keys removed: {len(removed_keys)}",
                f"Cache paths cleared: {len(cache_removed)}",
                "",
                "Your Brave profile was kept."
            ]

            progress.finish("Done.")
            show_text_report("Light Reset Summary", report)
            
            if not profile_removed:
                messagebox.showwarning("Manual Removal Required", "Light Reset finished, but Apple blocked the automatic removal of your SlimBrave Configuration Profile.\n\nYou must manually delete it by going to macOS System Settings -> Privacy & Security -> Profiles.")
            else:
                messagebox.showinfo("Light Reset", "Light Reset finished successfully.")
                
            set_status("Light Reset finished.")
        except Exception as e:
            write_log(f"Light reset failed: {e}")
            progress.finish("Failed.")
            messagebox.showerror("Light Reset", f"Light Reset failed.\n\n{e}")

    def do_hard_reset():
        if not confirm_hard_reset():
            set_status("Hard Reset cancelled.")
            return

        progress = ProgressDialog(root, "Hard Reset")
        try:
            progress.step(5, "Closing Brave...")
            stopped = kill_brave_family(progress)
            if not stopped:
                raise Exception("Brave could not be closed.")

            progress.step(15, "Checking current settings...")
            diagnosis_lines = diagnose_policy_sources()
            for line in diagnosis_lines:
                progress.log(line)

            progress.step(30, "Removing Configuration Profile (if installed)...")
            profile_installed_initially = is_profile_installed()
            if profile_installed_initially:
                profile_removed = remove_mobileconfig_profile()
                if profile_removed:
                    progress.log("Configuration Profile natively removed via CLI.")
                else:
                    progress.log("Configuration Profile requires manual removal via System Settings.")
            else:
                progress.log("No Configuration Profile detected.")
                profile_removed = True

            progress.step(40, "Removing old legacy policy files...")
            removed_files = remove_managed_pref_files()
            if removed_files:
                for p in removed_files:
                    progress.log(f"Removed: {p}")
            else:
                progress.log("No legacy policy files found.")

            progress.step(45, "Removing old live-domain keys...")
            removed_keys = strip_legacy_policy_keys_from_live_domain()
            progress.log(f"Removed keys: {len(removed_keys)}")
            for k in removed_keys:
                progress.log(f" - {k}")

            progress.step(58, "Refreshing macOS cache...")
            flush_pref_cache()

            progress.step(70, "Clearing Brave caches...")
            cache_removed = clear_brave_runtime_caches()
            progress.log(f"Cache paths cleared: {len(cache_removed)}")
            flush_pref_cache()
            progress.log("macOS preference cache refreshed again.")

            progress.step(84, "Moving Brave profile to backup...")
            backup_path = quarantine_brave_user_data()
            if backup_path:
                progress.log(f"Backup: {backup_path}")
            else:
                progress.log("Created a new Brave data folder.")

            progress.step(95, "Refreshing app...")
            os.makedirs(BRAVE_USER_DATA_DIR, exist_ok=True)
            apply_payload_to_ui({})
            save_current_state()
            reload_ui_from_registry()
            set_dirty_state(False)

            report = [
                "Hard Reset finished.",
                "",
                "Checks:",
                *diagnosis_lines,
                "",
                f"Legacy files removed: {len(removed_files)}",
                f"Profile CLI removal: {'Success / Not Required' if profile_removed else 'Manual removal required'}",
                f"Old live-domain keys removed: {len(removed_keys)}",
                f"Cache paths cleared: {len(cache_removed)}",
                f"Profile backup: {backup_path if backup_path else '(new folder created)'}",
                "",
                "A fresh Brave profile will be created on next launch."
            ]

            progress.finish("Done.")
            show_text_report("Hard Reset Summary", report)
            
            if not profile_removed:
                messagebox.showwarning("Manual Removal Required", "Hard Reset finished, but Apple blocked the automatic removal of your SlimBrave Configuration Profile.\n\nYou must manually delete it by going to macOS System Settings -> Privacy & Security -> Profiles.")
            else:
                messagebox.showinfo("Hard Reset", "Hard Reset finished successfully.")
                
            set_status("Hard Reset finished.")
        except Exception as e:
            write_log(f"Hard reset failed: {e}")
            progress.finish("Failed.")
            messagebox.showerror("Hard Reset", f"Hard Reset failed.\n\n{e}")

    def reset_settings():
        mode = choose_reset_mode()
        if mode == "light":
            do_light_reset()
        elif mode == "hard":
            do_hard_reset()
        else:
            set_status("Reset cancelled.")

    PRESETS = {'Maximum Privacy': (['AccessibilityImageLabelsEnabled',
                          'AutofillAddressEnabled',
                          'AutofillCreditCardEnabled',
                          'BasicAuthOverHttpEnabled',
                          'BlockExternalExtensions',
                          'BlockThirdPartyCookies',
                          'BraveAIChatEnabled',
                          'BraveDeAmpEnabled',
                          'BraveDebouncingEnabled',
                          'BraveLocalAIEnabled',
                          'BraveNewsDisabled',
                          'BraveP3AEnabled',
                          'BravePlaylistEnabled',
                          'BraveRewardsDisabled',
                          'BraveSpeedreaderEnabled',
                          'BraveStatsPingEnabled',
                          'BraveTalkDisabled',
                          'BraveTrackingQueryParametersFilteringEnabled',
                          'BraveVPNDisabled',
                          'BraveWalletDisabled',
                          'BraveWaybackMachineEnabled',
                          'BraveWebDiscoveryEnabled',
                          'BrowserSignin',
                          'DefaultJavaScriptOptimizerSetting',
                          'ExtensionInstallTypeBlocklist',
                          'ExternalProtocolDialogShowAlwaysOpenCheckbox',
                          'BraveGlobalPrivacyControlEnabled',
                          'HttpsOnlyMode',
                          'MetricsReportingEnabled',
                          'NetworkPredictionOptions',
                          'OriginKeyedProcessesEnabled',
                          'BraveReduceLanguageEnabled',
                          'RemoteDebuggingAllowed',
                          'SearchSuggestEnabled',
                          'SitePerProcess',
                          'SpellCheckServiceEnabled',
                          'UrlKeyedAnonymizedDataCollectionEnabled',
                          'WebRtcIPHandling',
                          'XSLTEnabled'],
                         {'DefaultGeolocationSetting': 'Block',
                          'DefaultNotificationsSetting': 'Block',
                          'DefaultPopupsSetting': 'Block',
                          'DefaultWebUsbGuardSetting': 'Block',
                          'DefaultSerialGuardSetting': 'Block',
                          'DefaultWebHidGuardSetting': 'Block',
                          'DefaultFileSystemReadGuardSetting': 'Block',
                          'DefaultClipboardSetting': 'Block',
                          'DefaultWindowManagementSetting': 'Block',
                          'DefaultLocalFontsSetting': 'Block',
                          'PaymentMethodQueryEnabled': 'Block',
                          'DefaultSensorsSetting': 'Block'},
                         'On',
                         'Automatic'),
     'High Security': (['BasicAuthOverHttpEnabled',
                        'BlockExternalExtensions',
                        'BlockThirdPartyCookies',
                        'BraveAIChatEnabled',
                        'BraveLocalAIEnabled',
                        'BraveNewsDisabled',
                        'BraveP3AEnabled',
                        'BravePlaylistEnabled',
                        'BraveRewardsDisabled',
                        'BraveSpeedreaderEnabled',
                        'BraveStatsPingEnabled',
                        'BraveTalkDisabled',
                        'BraveVPNDisabled',
                        'BraveWalletDisabled',
                        'BraveWaybackMachineEnabled',
                        'BraveWebDiscoveryEnabled',
                        'DefaultJavaScriptOptimizerSetting',
                        'ExtensionInstallTypeBlocklist',
                        'ExternalProtocolDialogShowAlwaysOpenCheckbox',
                        'HttpsOnlyMode',
                        'MetricsReportingEnabled',
                        'OriginKeyedProcessesEnabled',
                        'RemoteDebuggingAllowed',
                        'SSLErrorOverrideAllowed',
                        'DisableSafeBrowsingProceedAnyway',
                        'SitePerProcess',
                        'UrlKeyedAnonymizedDataCollectionEnabled',
                        'XSLTEnabled'],
                       {'DefaultPopupsSetting': 'Block',
                        'DefaultWebUsbGuardSetting': 'Block',
                        'DefaultSerialGuardSetting': 'Block',
                        'DefaultWebHidGuardSetting': 'Block',
                        'DefaultFileSystemReadGuardSetting': 'Block',
                        'DefaultClipboardSetting': 'Block'},
                       'On',
                       'Automatic'),
     'Performance Focused': (['BraveLocalAIEnabled',
                              'BraveNewsDisabled',
                              'BravePlaylistEnabled',
                              'BraveRewardsDisabled',
                              'BraveTalkDisabled',
                              'BraveVPNDisabled',
                              'BraveWalletDisabled',
                              'EnableMediaRouter',
                              'HighEfficiencyModeEnabled'],
                             {},
                             'On',
                             ''),
     'Strict Parental Controls': (['AllowDeletingBrowserHistory',
                                   'BasicAuthOverHttpEnabled',
                                   'BraveAIChatEnabled',
                                   'BraveLocalAIEnabled',
                                   'BrowserGuestModeEnabled',
                                   'ExtensionInstallBlocklist',
                                   'ExtensionInstallTypeBlocklist',
                                   'ForceGoogleSafeSearch',
                                   'ForceYouTubeRestrict',
                                   'IncognitoModeAvailability',
                                   'PromptForDownloadLocation',
                                   'RemoteDebuggingAllowed',
                                   'SSLErrorOverrideAllowed',
                                   'DisableSafeBrowsingProceedAnyway',
                                   'SpellCheckServiceEnabled',
                                   'SyncDisabled',
                                   'TorDisabled'],
                                  {'DefaultPopupsSetting': 'Block',
                                   'DefaultNotificationsSetting': 'Block'},
                                  'On',
                                  'Secure'),
     'Balanced Privacy': (['BasicAuthOverHttpEnabled',
                           'BlockExternalExtensions',
                           'BlockThirdPartyCookies',
                           'BraveDeAmpEnabled',
                           'BraveDebouncingEnabled',
                           'BraveLocalAIEnabled',
                           'BraveNewsDisabled',
                           'BraveP3AEnabled',
                           'BravePlaylistEnabled',
                           'BraveRewardsDisabled',
                           'BraveStatsPingEnabled',
                           'BraveTrackingQueryParametersFilteringEnabled',
                           'BraveWalletDisabled',
                           'ExtensionInstallTypeBlocklist',
                           'BraveGlobalPrivacyControlEnabled',
                           'MetricsReportingEnabled',
                           'RemoteDebuggingAllowed',
                           'SpellCheckServiceEnabled',
                           'UrlKeyedAnonymizedDataCollectionEnabled'],
                          {'DefaultPopupsSetting': 'Block',
                           'PaymentMethodQueryEnabled': 'Block',
                           'DefaultSensorsSetting': 'Block'},
                          'On',
                          'Automatic'),
     'Developer': (['BraveDeAmpEnabled',
                    'BraveDebouncingEnabled',
                    'BraveLocalAIEnabled',
                    'BraveNewsDisabled',
                    'BravePlaylistEnabled',
                    'BraveRewardsDisabled',
                    'BraveWalletDisabled',
                    'SpellCheckServiceEnabled'],
                   {},
                   'On',
                   ''),
     'Brave Origin': (['BraveAIChatEnabled',
                       'EmailAliasesEnabled',
                       'BraveLocalAIEnabled',
                       'BraveNewsDisabled',
                       'BraveP3AEnabled',
                       'BravePlaylistEnabled',
                       'BraveRewardsDisabled',
                       'BraveSpeedreaderEnabled',
                       'BraveStatsPingEnabled',
                       'BraveTalkDisabled',
                       'BraveVPNDisabled',
                       'BraveWalletDisabled',
                       'BraveWaybackMachineEnabled',
                       'BraveWebDiscoveryEnabled',
                       'TorDisabled'],
                      {},
                      '',
                      '')}
    FAMILY_DOH = "https://family.cloudflare-dns.com/dns-query{?dns}"

    def preset_tooltip(text, key, permission=False):
        description = text.split("\n\nSuggested Settings", 1)[0]
        def choice(name):
            features, perms, _, _ = PRESETS[name]
            if key == "SafeBrowsing":
                return PRESETS[name][2] or "Not Set"
            if key == "DnsMode":
                return PRESETS[name][3] or "Not Set"
            if permission:
                return perms.get(key, "Not Set")
            return "Ticked" if key in features else "Unticked"
        reference = f"Suggested Settings for Privacy: {choice('Maximum Privacy')} | Security: {choice('High Security')}"
        states = "\n".join(f"{name}: {choice(name)}" for name in PRESETS)
        return f"{description}\n\n{reference}\n\nPreset selections:\n{states}"

    def apply_preset(preset_type):
        nonlocal suspend_dirty_tracking, preset_preview
        if preset_type not in PRESETS:
            return
        features, permissions, safe_browsing, dns_mode = PRESETS[preset_type]
        before = frozenset(json.loads(baseline_state or "{}").get("Features", ()))
        selected = {key for key in features}
        preset_preview = (before, frozenset(selected), PRESETS[preset_type])
        suspend_dirty_tracking = True
        try:
            for key, var in all_feature_vars.items():
                var.set(int(key in features))
            for key, var in all_perm_vars.items():
                var.set(permissions.get(key, "Not Set"))
            sb_var.set(safe_browsing)
            dns_var.set(dns_mode)
            dns_tpl_var.set(FAMILY_DOH if dns_mode == "Secure" else "")
        finally:
            suspend_dirty_tracking = False
        refresh_preset_colors()
        check_dirty_state()
        set_status(f"{preset_type} preview: {colour_legend}. Apply to generate a profile.")

    root.grid_rowconfigure(0, weight=1)
    root.grid_rowconfigure(1, weight=0)
    root.grid_columnconfigure(0, weight=1)

    container = tk.Frame(root, bg="#191919")
    container.grid(row=0, column=0, sticky="nsew")
    container.grid_rowconfigure(1, weight=1)
    container.grid_columnconfigure(0, weight=1)

    top_frame = tk.Frame(container, bg="#191919")
    top_frame.grid(row=0, column=0, sticky="ew", padx=15, pady=(15, 15))
    inner_top = tk.Frame(top_frame, bg="#191919")
    inner_top.pack(fill="x")

    tk.Label(inner_top, text="Channel:", font=("sans-serif", 12, "bold"), fg="#87CEFA", bg="#191919").pack(side="left")

    chan_var = tk.StringVar(value=list(installed_channels.keys())[0])
    def on_channel_change(*args):
        nonlocal current_channel_info
        sel = chan_var.get()
        if sel in installed_channels:
            current_channel_info = installed_channels[sel]
            update_paths_for_channel(current_channel_info)
            reload_ui_from_registry()
            
    chan_var.trace_add("write", on_channel_change)
    chan_cb = ttk.Combobox(inner_top, textvariable=chan_var, values=list(installed_channels.keys()), state="readonly", width=10, style="Dark.TCombobox")
    chan_cb.pack(side="left", padx=(5, 20))
    create_tooltip(chan_cb, "Select which installed Brave release channel you would like to manage policies for.")

    tk.Label(inner_top, text="Presets:", font=("sans-serif", 12, "bold"), fg="#87CEFA", bg="#191919").pack(side="left", padx=(10, 5))

    preset_var = tk.StringVar(value="")
    
    active_preset = ""
    switching_preset = False

    def snapshot_signature(snapshot):
        return (frozenset(snapshot["Features"]), snapshot["Permissions"],
                snapshot["SafeBrowsing"], snapshot["DnsMode"], snapshot["DnsTemplate"].strip())

    def matches_any_preset(snapshot):
        signature = snapshot_signature(snapshot)
        for features, permissions, safe_browsing, dns_mode in PRESETS.values():
            enabled = frozenset(k for k in features)
            if signature == (enabled, permissions, safe_browsing, dns_mode,
                             FAMILY_DOH if dns_mode == "Secure" else ""):
                return True
        return False

    def confirm_preset_switch():
        dialog = tk.Toplevel(root)
        dialog.title("Unsaved selections")
        dialog.transient(root)
        dialog.configure(bg="#232323", padx=20, pady=16)
        choice = None

        def finish(value):
            nonlocal choice
            choice = value
            dialog.destroy()

        tk.Label(dialog, text="You have unsaved selections that don't match a preset.\n"
                 "Use Apply Settings, finish in System Settings, then pull settings before comparing another preset.\n\n"
                 "Do you want to save your changes now?", justify="left",
                 bg="#232323", fg="white").pack(anchor="w", pady=(0, 14))
        buttons = tk.Frame(dialog, bg="#232323")
        buttons.pack(fill="x")
        yes = ttk.Button(buttons, text="Yes, Apply My Settings Selections", command=lambda: finish(True))
        yes.pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="No, Discard Selections", command=lambda: finish(False)).pack(side="left")
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(None))
        dialog.bind("<Escape>", lambda _: finish(None))
        dialog.wait_visibility()
        dialog.grab_set()
        yes.focus_set()
        root.wait_window(dialog)
        return choice

    def on_preset_change(_event=None):
        nonlocal active_preset, switching_preset
        if switching_preset:
            return
        requested = preset_var.get()
        switching_preset = True
        try:
            current = get_ui_snapshot()
            applied = json.loads(baseline_state) if baseline_state else current
            if snapshot_signature(current) != snapshot_signature(applied) and not matches_any_preset(current):
                decision = confirm_preset_switch()
                if decision is None:
                    preset_var.set(active_preset)
                    return
                if decision:
                    preset_var.set(active_preset)
                    apply_settings()
                    return
            apply_preset(requested)
            active_preset = requested
        finally:
            switching_preset = False

    preset_cb = ttk.Combobox(inner_top, textvariable=preset_var, values=["Maximum Privacy", "High Security", "Performance Focused", "Strict Parental Controls", "Balanced Privacy", "Developer", "Brave Origin"], state="readonly", width=22, style="Dark.TCombobox")
    preset_cb.pack(side="left", padx=5)
    preset_cb.bind("<<ComboboxSelected>>", on_preset_change)
    create_tooltip(preset_cb, "Select a preset to automatically configure recommended settings.")

    save_status_label = tk.Label(inner_top, textvariable=save_status_var, bg="#191919", fg="#90EE90", font=("sans-serif", 10, "bold"))
    save_status_label.pack(side="right", padx=(50, 0))

    class ScrollableFrame(tk.Frame):
        touchpad_supported = None

        def __init__(self, parent, bg, **kwargs):
            super().__init__(parent, bg=bg, **kwargs)
            if ScrollableFrame.touchpad_supported is None:
                try:
                    self.bind("<TouchpadScroll>", lambda e: None)
                    self.unbind("<TouchpadScroll>")
                    ScrollableFrame.touchpad_supported = True
                except tk.TclError:
                    ScrollableFrame.touchpad_supported = False
            self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
            self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar_view, style="Dark.Vertical.TScrollbar")
            self.inner_frame = tk.Frame(self.canvas, bg=bg)

            self.canvas.configure(yscrollcommand=self.scrollbar.set)
            self.canvas_window = self.canvas.create_window((0, 0), window=self.inner_frame, anchor="nw")

            self.inner_frame.bind("<Configure>", self._on_inner_configure)
            self.canvas.bind("<Configure>", self._on_canvas_configure)

            self.scrollbar.pack(side="right", fill="y")
            self.canvas.pack(side="left", fill="both", expand=True)

            self._bind_mousewheel(self.canvas)

        def _has_overflow(self):
            bounds = self.canvas.bbox(self.canvas_window)
            return bool(bounds and bounds[3] > self.canvas.winfo_height())

        def _sync_scrollregion(self):
            canvas = self.canvas
            bounds = canvas.bbox(self.canvas_window)
            if not bounds:
                return
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(),
                                           max(bounds[3], canvas.winfo_height())))
            if not self._has_overflow():
                canvas.yview_moveto(0)

        def _on_inner_configure(self, event):
            self._sync_scrollregion()

        def _on_canvas_configure(self, event):
            self.canvas.itemconfig(self.canvas_window, width=event.width)
            self._sync_scrollregion()

        def _scrollbar_view(self, *args):
            if self._has_overflow():
                self.canvas.yview(*args)

        def _on_mousewheel(self, event):
            if event.num == 4:
                delta = -1
            elif event.num == 5:
                delta = 1
            else:
                # Whole notches report multiples of 120; macOS and high-resolution
                # wheels report smaller deltas that int() would round to zero.
                delta = -int(event.delta / 120) if abs(event.delta) >= 120 else 0
                if not delta and event.delta:
                    delta = -1 if event.delta > 0 else 1
            self.scroll(delta)
            return "break"

        def _on_touchpad(self, event):
            # Tk 9 reports two-finger trackpad scrolling as <TouchpadScroll>, not
            # <MouseWheel>, with the X and Y pixel deltas packed into %D.
            dy = event.delta & 0xFFFF
            if dy >= 0x8000:
                dy -= 0x10000
            if dy and self._has_overflow():
                region = self.canvas.cget("scrollregion").split()
                total = float(region[3]) if len(region) == 4 else 0.0
                if total > 0:
                    top = self.canvas.canvasy(0) - dy
                    self.canvas.yview_moveto(max(0.0, top) / total)
            return "break"

        def _bind_mousewheel(self, widget):
            widget.bind("<MouseWheel>", self._on_mousewheel, add="+")
            widget.bind("<Button-4>", self._on_mousewheel, add="+")
            widget.bind("<Button-5>", self._on_mousewheel, add="+")
            if ScrollableFrame.touchpad_supported:
                widget.bind("<TouchpadScroll>", self._on_touchpad, add="+")
            for child in widget.winfo_children():
                self._bind_mousewheel(child)

        def bind_children(self):
            self._bind_mousewheel(self.inner_frame)

        def scroll(self, delta):
            if delta and self._has_overflow():
                self.canvas.yview_scroll(int(delta), "units")

    main_frame = tk.Frame(container, bg="#191919")
    main_frame.grid(row=1, column=0, sticky="nsew", padx=15, pady=(0, 5))
    main_frame.grid_columnconfigure(0, weight=1)
    main_frame.grid_columnconfigure(1, weight=1)
    main_frame.grid_columnconfigure(2, weight=1)
    main_frame.grid_rowconfigure(0, weight=1)

    left_scroll = ScrollableFrame(main_frame, bg="#191919")
    left_scroll.grid(row=0, column=0, sticky="nsew", padx=6)
    mid_scroll = ScrollableFrame(main_frame, bg="#191919")
    mid_scroll.grid(row=0, column=1, sticky="nsew", padx=6)
    right_scroll = ScrollableFrame(main_frame, bg="#191919")
    right_scroll.grid(row=0, column=2, sticky="nsew", padx=6)

    left_panel = tk.Frame(left_scroll.inner_frame, bg="#232323", bd=0, highlightthickness=1, highlightbackground="#3c3c3c")
    left_panel.pack(fill="both", expand=True)
    mid_panel = tk.Frame(mid_scroll.inner_frame, bg="#232323", bd=0, highlightthickness=1, highlightbackground="#3c3c3c")
    mid_panel.pack(fill="both", expand=True)
    right_panel = tk.Frame(right_scroll.inner_frame, bg="#232323", bd=0, highlightthickness=1, highlightbackground="#3c3c3c")
    right_panel.pack(fill="both", expand=True)

    def populate_checkboxes(parent, title, feature_list):
        tk.Label(parent, text=title, font=("sans-serif", 11, "bold"), fg="#FFA07A", bg="#232323").pack(anchor="w", pady=(8, 4), padx=12)
        for feat in feature_list:
            var = tk.IntVar()
            all_feature_vars[feat["Key"]] = var
            var.trace_add("write", check_dirty_state)
            row = tk.Frame(parent, bg="#232323")
            row.pack(anchor="w", padx=16, pady=1)
            cb = ttk.Checkbutton(row, text=feat["Name"], variable=var)
            cb.pack(side="left")
            marker = tk.Label(row, text=" ", width=3, bg="#232323", padx=0, pady=0,
                              font=("sans-serif", 9))
            marker.pack(side="right", before=cb, padx=(4, 0))
            feature_widgets[feat["Key"]] = (cb, marker, create_tooltip(marker, ""))
            var.trace_add("write", refresh_preset_colors)
            create_tooltip(cb, preset_tooltip(feat["ToolTip"], feat["Key"]))

    populate_checkboxes(left_panel, "Telemetry and Reporting", telemetry_features)
    populate_checkboxes(left_panel, "Privacy and Security", privacy_features)
    populate_checkboxes(mid_panel, "Brave Features", brave_features)
    populate_checkboxes(mid_panel, "Performance and Bloat", perf_features)
    populate_checkboxes(right_panel, "Permissions & Access", access_features)
    
    def enforce_mutually_exclusive(key1, key2):
        def trace_func(*args, trigger=None):
            if all_feature_vars[key1].get() == 1 and all_feature_vars[key2].get() == 1:
                if trigger == key1:
                    all_feature_vars[key2].set(0)
                else:
                    all_feature_vars[key1].set(0)
        all_feature_vars[key1].trace_add("write", lambda *a: trace_func(*a, trigger=key1))
        all_feature_vars[key2].trace_add("write", lambda *a: trace_func(*a, trigger=key2))
        
    enforce_mutually_exclusive("HardwareAccelerationModeEnabled_Force", "HardwareAccelerationModeEnabled_Disable")

    tk.Label(right_panel, text="Site Default Permissions", font=("sans-serif", 11, "bold"), fg="#FFA07A", bg="#232323").pack(anchor="w", pady=(12, 6), padx=12)

    for perm in permission_settings:
        frame = tk.Frame(right_panel, bg="#232323")
        frame.pack(fill="x", padx=16, pady=1)
        lbl = tk.Label(frame, text=perm["Name"], fg="white", bg="#232323", width=16, anchor="w", font=("sans-serif", 9))
        lbl.pack(side="left")
        create_tooltip(lbl, preset_tooltip(perm["ToolTip"], perm["Key"], permission=True))

        var = tk.StringVar(value="Not Set")
        all_perm_vars[perm["Key"]] = var
        var.trace_add("write", check_dirty_state)
        cb = ttk.Combobox(frame, textvariable=var, values=perm["Options"], state="readonly", width=10, style="Dark.TCombobox")
        cb.pack(side="right")
        register_value_marker(frame, perm["Key"], var, cb, lbl)
        create_tooltip(cb, preset_tooltip(perm["ToolTip"], perm["Key"], permission=True))

    spacer = tk.Frame(right_panel, bg="#232323", height=8)
    spacer.pack(fill="x")

    sb_f = tk.Frame(right_panel, bg="#232323")
    sb_f.pack(fill="x", padx=16, pady=2)
    sb_lbl = tk.Label(sb_f, text="Safe Browsing:", fg="white", bg="#232323", width=12, anchor="w", font=("sans-serif", 9))
    sb_lbl.pack(side="left")
    sb_var = tk.StringVar()
    sb_var.trace_add("write", check_dirty_state)
    sb_cb = ttk.Combobox(sb_f, textvariable=sb_var, values=["On", "Off"], state="readonly", width=10, style="Dark.TCombobox")
    sb_cb.pack(side="left", padx=8)
    register_value_marker(sb_f, "SafeBrowsing", sb_var, sb_cb, sb_lbl, "SafeBrowsing")
    sb_tt = preset_tooltip("On uses Standard Safe Browsing. Off removes phishing and malware warnings. Not Set leaves the browser default.", "SafeBrowsing")
    create_tooltip(sb_lbl, sb_tt)
    create_tooltip(sb_cb, sb_tt)

    dns_f = tk.Frame(right_panel, bg="#232323")
    dns_f.pack(fill="x", padx=16, pady=2)
    dns_lbl = tk.Label(dns_f, text="DNS Over HTTPS:", fg="white", bg="#232323", width=12, anchor="w", font=("sans-serif", 9))
    dns_lbl.pack(side="left")
    dns_var = tk.StringVar()
    dns_var.trace_add("write", check_dirty_state)
    dns_cb = ttk.Combobox(dns_f, textvariable=dns_var, values=["Automatic", "Off", "Secure", "Custom"], state="readonly", width=10, style="Dark.TCombobox")
    dns_cb.pack(side="left", padx=8)
    register_value_marker(dns_f, "DnsMode", dns_var, dns_cb, dns_lbl, "DnsMode")
    dns_tt = preset_tooltip("Automatic can fall back to unencrypted DNS. Secure requires a trusted DoH endpoint. Off disables browser DoH, not system DNS encryption.", "DnsMode")
    create_tooltip(dns_lbl, dns_tt)
    create_tooltip(dns_cb, dns_tt)

    dns_tpl_f = tk.Frame(right_panel, bg="#232323")
    dns_tpl_f.pack(fill="x", padx=16, pady=2)
    dns_tpl_lbl = tk.Label(dns_tpl_f, text="DoH Template:", fg="white", bg="#232323", width=12, anchor="w", font=("sans-serif", 9))
    dns_tpl_lbl.pack(side="left")
    dns_tpl_var = tk.StringVar()
    dns_tpl_var.trace_add("write", check_dirty_state)
    dns_tpl_entry = tk.Entry(dns_tpl_f, textvariable=dns_tpl_var, bg="#161616", fg="white", insertbackground="white", relief="flat")
    dns_tpl_entry.pack(side="left", fill="x", expand=True, padx=8)
    register_value_marker(dns_tpl_f, "DnsTemplate", dns_tpl_var, dns_tpl_entry, dns_tpl_lbl, "DnsTemplate")
    dns_tpl_tt = "Specifies the DoH resolver URL template when 'Custom' or 'Secure' is selected.\n\nSuggested Settings for Privacy: (Blank) | Security: (Blank)"
    create_tooltip(dns_tpl_entry, dns_tpl_tt)

    left_scroll.bind_children()
    mid_scroll.bind_children()
    right_scroll.bind_children()

    bottom_bar = tk.Frame(root, bg="#2d2d2d", height=70)
    bottom_bar.grid(row=1, column=0, sticky="ew")
    bottom_bar.grid_propagate(False)

    btn_frame = tk.Frame(bottom_bar, bg="#2d2d2d")
    btn_frame.pack(side="top", fill="x", pady=5)

    ttk.Button(btn_frame, text="Export Settings", style="Export.TButton", command=export_settings).pack(side="left", expand=True, padx=5)
    ttk.Button(btn_frame, text="Import Settings", style="Import.TButton", command=import_settings).pack(side="left", expand=True, padx=5)
    ttk.Button(btn_frame, text="Pull Settings from Brave", style="Reload.TButton", command=reload_ui_from_registry).pack(side="left", expand=True, padx=5)
    ttk.Button(btn_frame, text="Apply Settings", style="Apply.TButton", command=apply_settings).pack(side="left", expand=True, padx=5)
    ttk.Button(btn_frame, text="Reset All Settings", style="Reset.TButton", command=reset_settings).pack(side="left", expand=True, padx=5)

    status_label = tk.Label(bottom_bar, textvariable=status_var, bg="#2d2d2d", fg="#aaaaaa", font=("courier", 10), anchor="w", padx=10)
    status_label.pack(side="bottom", fill="x")

    root.after(100, reload_ui_from_registry)
    root.mainloop()

if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Run SlimBrave as your desktop user, not with sudo.")
    dependency_setup()
    main()
    
