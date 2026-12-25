# Input: ps -ww -axo pid=,ppid=,pgid=,uid=,stat=,lstart=,command=
# Only match the current account's known installed Python launcher paths.
# Never match arbitrary Python, shell command substrings, or another account.
function module_kind(cmd, prefix, tail, release, slash, flags) {
    if (index(cmd, prefix) != 1) return ""
    tail = substr(cmd, length(prefix)+1)
    slash = index(tail, "/")
    if (!slash) return ""
    release = substr(tail, 1, slash-1)
    if (release !~ /^[0-9]+\.[0-9]+\.[0-9]+\.[A-Za-z0-9]+$/) return ""
    tail = substr(tail, slash)
    if (!match(tail, /^\/venv\/bin\/python([0-9]+(\.[0-9]+)*)?[[:space:]]+/)) return ""
    flags = substr(tail, RLENGTH+1)
    # Recognize only the actual entry points and interpreter flags we ship.
    if (flags ~ /^(-u[[:space:]]+)?(-X[[:space:]]+faulthandler[[:space:]]+)?-m[[:space:]]+(stemulate|stemscribe)\.gui([[:space:]]|$)/) return "gui"
    if (flags ~ /^(-u[[:space:]]+)?(-X[[:space:]]+faulthandler[[:space:]]+)?-m[[:space:]]+(stemulate|stemscribe)\.(job_worker|pitch_worker)([[:space:]]|$)/) return "worker"
    if (flags ~ /^(-u[[:space:]]+)?(-X[[:space:]]+faulthandler[[:space:]]+)?-m[[:space:]]+(stemulate|stemscribe)\.cli([[:space:]]|$)/) return "worker"
    return ""
}
BEGIN {
    root = ENVIRON["HOME"] "/Library/Application Support/Stemulate/releases/"
    legacy = ENVIRON["HOME"] "/Library/Application Support/StemScribe/releases/"
}
NF >= 11 && $1 ~ /^[0-9]+$/ && $4 == owner && $5 !~ /^Z/ {
    pid = $1
    if (pid <= 1) next
    cmd = $0
    for (i=1; i<=10; i++) sub(/^[[:space:]]*[^[:space:]]+[[:space:]]*/, "",cmd)
    stamp = $6 " " $7 " " $8 " " $9 " " $10
    if (mode == "identity") {
        if (pid == target) printf "%s\t%s\n",stamp,cmd
        next
    }
    parent[pid] = $2
    group[pid] = $3
    command[pid] = cmd
    started[pid] = stamp
    kind = module_kind(cmd,root)
    if (!kind) kind = module_kind(cmd,legacy)
    if (kind) {
        selected[pid] = kind
        if (kind == "worker") {
            tree[pid] = 1
            # Desktop job workers run in dedicated sessions. Do not use
            # a GUI/terminal process group as a blanket kill target.
            if (group[pid] == pid) dedicated[group[pid]] = 1
        }
    }
}
END {
    if (mode == "identity") exit
    # Include same-account group members from a verified dedicated worker
    # and the descendants of verified workers, even if a child is not Python.
    for (pid in command) if (group[pid] in dedicated) {
        if (!(pid in selected)) selected[pid] = "child"
        tree[pid] = 1
    }
    do {
        changed = 0
        for (pid in command) if (!(pid in tree) && parent[pid] in tree) {
            tree[pid] = 1
            if (!(pid in selected)) selected[pid] = "child"
            changed = 1
        }
    } while (changed)
    # Stop the GUI first so it cannot schedule another track.
    for (pid in selected) if (selected[pid] == "gui")
        printf "%s\t%s\t%s\t%s\n",pid,selected[pid],started[pid],command[pid]
    for (pid in selected) if (selected[pid] != "gui")
        printf "%s\t%s\t%s\t%s\n",pid,selected[pid],started[pid],command[pid]
}
