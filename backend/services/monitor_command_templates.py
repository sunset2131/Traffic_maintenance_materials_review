"""Static monitoring command templates; generated strings are never executed here."""
import shlex


def quote_ps(value):
    return "'" + str(value).replace("'", "''") + "'"


def build_command(shell, check_type, parameters, process_mode="executable"):
    quote = shlex.quote if shell == "bash" else quote_ps
    values = {key: quote(value) for key, value in parameters.items()}
    if shell == "bash":
        script, dependencies = _bash(check_type, values, process_mode)
        return "(\nexport LC_ALL=C\n" + script + "\n)", ["bash", *dependencies]
    script, dependencies = _powershell(check_type, values, process_mode)
    return "& {\n$ErrorActionPreference='Stop'\ntry {\n" + script + "\n} catch { 'ERROR'; exit 1 }\n}", ["PowerShell", *dependencies]


def _bash(check_type, value, process_mode):
    fail = "printf '%s\\n' ERROR; exit 1"
    ok = "printf '%s\\n' OK"
    if check_type == "icmp_alive":
        return f"if timeout 5 ping -c 1 -W 5 -- {value['host']} >/dev/null 2>&1; then {ok}; else {fail}; fi", ["timeout", "ping"]
    if check_type.startswith("tcp_connect_"):
        probe = f"timeout 5 bash -c 'exec 3<>\"/dev/tcp/$1/$2\"' _ {value['host']} {value['port']} >/dev/null 2>&1"
        if check_type.endswith("latency_ms"):
            script = f"start=$(date +%s%3N) || {{ {fail}; }}\n[[ $start =~ ^[0-9]+$ ]] || {{ {fail}; }}\n"
            script += f"if {probe}; then end=$(date +%s%3N) || {{ {fail}; }}; [[ $end =~ ^[0-9]+$ ]] && (( end >= start )) || {{ {fail}; }}; printf '%s\\n' \"$((end-start))\"; else {fail}; fi"
            return script, ["timeout", "GNU date"]
        return f"if {probe}; then {ok}; else {fail}; fi", ["timeout"]
    if check_type == "process_exists":
        script = f"processes=$(ps -eo pid=,comm=,args=) || {{ {fail}; }}\n"
        script += f"if printf '%s\\n' \"$processes\" | awk -v marker={value['process_name']} -v mode='{process_mode}' -v own=\"$$\" '"
        script += "$1 == own || $2 == \"bash\" || $2 == \"sh\" || $2 == \"awk\" || $2 == \"timeout\" {next} "
        script += "mode == \"executable\" {count=split(marker,names,\"[|]\"); for (position=1; position<=count; position++) if ($2 == names[position]) found=1; next} "
        script += "($2 == \"java\" || $2 == \"javaw\") {for (position=3; position<=NF; position++) if ($position == marker) found=1} END {exit !found}'"
        return script + f"; then {ok}; else {fail}; fi", ["ps", "awk"]
    if check_type.startswith("disk_"):
        script = f"path={value['mount_point']}\n[ -e \"$path\" ] || {{ {fail}; }}\ndata=$(df -B1 --output=size,avail -- \"$path\" 2>/dev/null) || {{ {fail}; }}\n"
        script += "numbers=$(printf '%s\\n' \"$data\" | awk 'NR==2 {print $1, $2}')\nread -r total free extra <<< \"$numbers\"\n"
        script += f"[[ $total =~ ^[0-9]+$ && $free =~ ^[0-9]+$ && -z $extra ]] || {{ {fail}; }}\n"
        if check_type == "disk_total_bytes":
            script += "printf '%s\\n' \"$total\""
        elif check_type == "disk_free_bytes":
            script += "printf '%s\\n' \"$free\""
        else:
            script += "awk -v total=\"$total\" -v free=\"$free\" 'BEGIN {if (total<=0 || free>total) exit 1; printf \"%.2f\\n\", (total-free)*100/total}' || { " + fail + "; }"
        return script, ["df (GNU coreutils)", "awk"]
    if check_type.startswith("http_"):
        script = f"result=$(curl --disable --globoff --silent --output /dev/null --connect-timeout 5 --max-time 5 --proto '=http,https' --request GET --write-out '%{{http_code}} %{{time_total}}' -- {value['url']}) || {{ {fail}; }}\nread -r code seconds <<< \"$result\"\n"
        if check_type == "http_status":
            result = ok
        else:
            result = "awk -v seconds=\"$seconds\" 'BEGIN {if (seconds !~ /^[0-9]+([.][0-9]+)?$/) exit 1; printf \"%.0f\\n\", seconds*1000}' || { " + fail + "; }"
        return script + f"case \"$code\" in 2[0-9][0-9]) {result};; *) {fail};; esac", ["curl", "awk"] if check_type == "http_latency_ms" else ["curl"]
    if check_type == "k8s_service_ready":
        script = f"endpoints=$(kubectl --context {value['context']} --namespace {value['namespace']} --request-timeout=5s get endpointslices -l {value['selector']} -o 'jsonpath={{range .items[*].endpoints[?(@.conditions.ready==true)]}}{{.addresses[0]}}{{\"\\n\"}}{{end}}' 2>/dev/null) || {{ {fail}; }}\n"
        return script + f"if [ -n \"$endpoints\" ]; then {ok}; else {fail}; fi", ["kubectl", "kubeconfig with EndpointSlice read permission"]
    raise ValueError(f"Unknown monitoring check: {check_type}")


def _powershell(check_type, value, process_mode):
    if check_type == "icmp_alive":
        script = f"$ping=New-Object System.Net.NetworkInformation.Ping\ntry {{ $reply=$ping.Send({value['host']},5000); if ($reply.Status -eq 'Success') {{ 'OK' }} else {{ 'ERROR'; exit 1 }} }} finally {{ $ping.Dispose() }}"
        return script, [".NET Ping"]
    if check_type.startswith("tcp_connect_"):
        result = "'OK'" if check_type == "tcp_connect_status" else "[Math]::Max(0,$watch.ElapsedMilliseconds)"
        script = f"$client=New-Object Net.Sockets.TcpClient\n$watch=[Diagnostics.Stopwatch]::StartNew()\ntry {{ $task=$client.ConnectAsync({value['host']},[int]{value['port']}); if (-not $task.Wait(5000)) {{ throw 'timeout' }}; {result} }} finally {{ $client.Dispose(); $watch.Stop() }}"
        return script, [".NET TcpClient"]
    if check_type == "process_exists":
        script = f"$marker={value['process_name']}\n$processes=Get-CimInstance Win32_Process\nif ($processes | Where-Object {{ $_.ProcessId -ne $PID -and "
        if process_mode == "executable":
            script += "($marker.Split('|') -contains $_.Name)"
        else:
            script += "($_.Name -in @('java.exe','javaw.exe')) -and (($_.CommandLine -split '\\s+') -contains $marker)"
        return script + " } | Select-Object -First 1) { 'OK' } else { 'ERROR'; exit 1 }", ["CIM Win32_Process"]
    if check_type.startswith("disk_"):
        script = f"$path={value['mount_point']}\n$entry=Get-Item -LiteralPath $path\n$volumes=@(Get-Volume -FilePath $entry.FullName)\nif ($volumes.Count -ne 1 -or $null -eq $volumes[0].Size -or $null -eq $volumes[0].SizeRemaining) {{ throw 'volume unavailable' }}\n$volume=$volumes[0]\n"
        if check_type == "disk_total_bytes":
            script += "([int64]$volume.Size).ToString([Globalization.CultureInfo]::InvariantCulture)"
        elif check_type == "disk_free_bytes":
            script += "([int64]$volume.SizeRemaining).ToString([Globalization.CultureInfo]::InvariantCulture)"
        else:
            script += "if ($volume.Size -le 0 -or $volume.SizeRemaining -gt $volume.Size) { throw 'invalid size' }; (($volume.Size-$volume.SizeRemaining)*100.0/$volume.Size).ToString('F2',[Globalization.CultureInfo]::InvariantCulture)"
        return script, ["Get-Item", "Storage module Get-Volume"]
    if check_type.startswith("http_"):
        script = f"$request=[Net.HttpWebRequest]::Create({value['url']})\n$request.Method='GET'; $request.AllowAutoRedirect=$false; $request.Timeout=5000; $request.ReadWriteTimeout=5000\n$watch=[Diagnostics.Stopwatch]::StartNew()\n$response=$null\ntry {{ $response=$request.GetResponse(); if ([int]$response.StatusCode -lt 200 -or [int]$response.StatusCode -ge 300) {{ throw 'HTTP status' }}; "
        script += "'OK'" if check_type == "http_status" else "[Math]::Max(0,$watch.ElapsedMilliseconds)"
        return script + " } finally { if ($null -ne $response) { $response.Close() }; $request.Abort(); $watch.Stop() }", [".NET HttpWebRequest"]
    if check_type == "k8s_service_ready":
        script = f"$endpoints=& kubectl --context {value['context']} --namespace {value['namespace']} --request-timeout=5s get endpointslices -l {value['selector']} -o 'jsonpath={{range .items[*].endpoints[?(@.conditions.ready==true)]}}{{.addresses[0]}}{{\"\\n\"}}{{end}}' 2>$null\n"
        return script + "if ($LASTEXITCODE -eq 0 -and ($endpoints -join '').Trim().Length -gt 0) { 'OK' } else { 'ERROR'; exit 1 }", ["kubectl", "kubeconfig with EndpointSlice read permission"]
    raise ValueError(f"Unknown monitoring check: {check_type}")
