import configparser
import os
import pwd

NON_LOGIN_SHELLS = {
    "/bin/false",
    "/usr/bin/false",
    "/sbin/nologin",
    "/usr/sbin/nologin",
    "/usr/bin/nologin",
    "/bin/nologin",
    "/usr/bin/git-shell",
}

SYSTEM_USERS = {"lightdm", "nobody", "guest", "games", "shutdown", "halt"}

MIN_UID = 1000
NOBODY_UID = 65534


def list_users():
    users = []
    for entry in pwd.getpwall():
        if entry.pw_uid < MIN_UID or entry.pw_uid >= NOBODY_UID:
            continue
        if entry.pw_name in SYSTEM_USERS:
            continue
        if entry.pw_shell in NON_LOGIN_SHELLS:
            continue
        users.append({
            "name": entry.pw_name,
            "real_name": entry.pw_gecos.split(",")[0].strip() or entry.pw_name,
            "uid": entry.pw_uid,
            "home": entry.pw_dir,
            "shell": entry.pw_shell,
        })
    users.sort(key=lambda u: u["uid"])
    return users


def _session_dirs():
    dirs = []
    for env in ("XDG_DATA_DIRS", "XDG_DATA_HOME"):
        value = os.environ.get(env)
        if value:
            dirs.extend(value.split(":"))
    dirs.extend(["/usr/share", "/usr/local/share"])
    seen = set()
    result = []
    for d in dirs:
        if not d or d in seen:
            continue
        seen.add(d)
        result.append(d)
    return result


def list_sessions():
    sessions = {}
    for data_dir in _session_dirs():
        for sub in ("xsessions", "wayland-sessions"):
            base = os.path.join(data_dir, sub)
            if not os.path.isdir(base):
                continue
            for filename in sorted(os.listdir(base)):
                if not filename.endswith(".desktop"):
                    continue
                key = filename[:-len(".desktop")]
                if key in sessions:
                    continue
                path = os.path.join(base, filename)
                try:
                    parser = configparser.ConfigParser(interpolation=None)
                    parser.read(path)
                    if not parser.has_section("Desktop Entry"):
                        continue
                    section = parser["Desktop Entry"]
                    if section.getboolean("Hidden", fallback=False):
                        continue
                    if section.getboolean("NoDisplay", fallback=False):
                        continue
                    name = section.get("Name", key)
                    comment = section.get("Comment", "")
                    sessions[key] = {
                        "key": key,
                        "name": name,
                        "comment": comment,
                        "type": sub.replace("-sessions", ""),
                    }
                except (configparser.Error, OSError):
                    continue
    return sorted(sessions.values(), key=lambda s: s["name"].lower())