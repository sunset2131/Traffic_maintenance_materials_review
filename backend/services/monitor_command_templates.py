"""Static monitoring command templates; generated strings are never executed here."""
import shlex


def quote_ps(value):
    return "'" + str(value).replace("'", "''") + "'"


def build_command(shell, check_type, parameters, process_mode="executable"):
    quote = shlex.quote if shell == "bash" else quote_ps
    values = {key: quote(value) for key, value in parameters.items()}
    if shell == "bash":
        script, dependencies = _bash(check_type, values, process_mode)
        return "(export LC_ALL=C; " + script.replace("\n", "; ") + ")", ["bash", *dependencies]
    script, dependencies = _powershell(check_type, values, process_mode)
    return "& { $ErrorActionPreference='Stop'; try { " + script.replace("\n", "; ") + " } catch { 'ERROR'; exit 1 } }", ["PowerShell", *dependencies]


def _bash(check_type, value, process_mode):
    fail = "echo ERROR; exit 1"
    ok = "echo OK"
    if check_type == "log_recently_updated":
        script = f"file={value['log_path']}; minutes={value['max_idle_minutes']}; "
        script += '[[ $minutes =~ ^[1-9][0-9]{0,8}$ && -f "$file" && -r "$file" ]] && '
        script += 'modified=$(stat -Lc %Y -- "$file" 2>/dev/null) && now=$(date +%s) && '
        script += '[[ $modified =~ ^[0-9]{1,12}$ && $now =~ ^[0-9]{1,12}$ ]] && '
        script += '(( 10#$now >= 10#$modified && 10#$now-10#$modified <= minutes*60 ))'
        return script + f" && {ok} || {{ {fail}; }}", ["stat (GNU coreutils)", "date"]
    if check_type == "icmp_alive":
        return f"timeout 5 ping -c 1 -W 5 -- {value['host']} >/dev/null 2>&1 && {ok} || {{ {fail}; }}", ["timeout", "ping"]
    if check_type.startswith("tcp_connect_"):
        probe = f"timeout 5 bash -c 'exec 3<>\"/dev/tcp/$1/$2\"' _ {value['host']} {value['port']} >/dev/null 2>&1"
        if check_type.endswith("latency_ms"):
            script = f"start=$(date +%s%3N) || {{ {fail}; }}\n[[ $start =~ ^[0-9]+$ ]] || {{ {fail}; }}\n"
            script += f"if {probe}; then end=$(date +%s%3N) || {{ {fail}; }}; [[ $end =~ ^[0-9]+$ ]] && (( end >= start )) || {{ {fail}; }}; printf '%s\\n' \"$((end-start))\"; else {fail}; fi"
            return script, ["timeout", "GNU date"]
        return f"{probe} && {ok} || {{ {fail}; }}", ["timeout"]
    if check_type == "process_exists":
        if process_mode == "executable":
            return f"pgrep -x -- {value['process_name']} >/dev/null 2>&1 && {ok} || {{ {fail}; }}", ["pgrep"]
        script = f"processes=$(ps -eo comm=,args=) || {{ {fail}; }}; "
        script += f"printf '%s\\n' \"$processes\" | awk -v marker={value['process_name']} '"
        script += "($1==\"java\" || $1==\"javaw\") {for(position=2;position<=NF;position++) if($position==marker) found=1} END {exit !found}'"
        return script + f" && {ok} || {{ {fail}; }}", ["ps", "awk"]
    if check_type.startswith("disk_"):
        script = f"data=$(df -B1 --output=size,avail -- {value['mount_point']} 2>/dev/null) || {{ {fail}; }}; "
        if check_type == "disk_total_bytes":
            result = "print $1"
        elif check_type == "disk_free_bytes":
            result = "print $2"
        else:
            result = 'printf "%.2f\\n", ($1-$2)*100/$1'
        script += "printf '%s\\n' \"$data\" | awk 'NR==2 && NF==2 && $1~/^[0-9]+$/ && $2~/^[0-9]+$/ && $1>0 && $2<=$1 {valid=1; " + result + "} END {exit !valid}' || { " + fail + "; }"
        return script, ["df (GNU coreutils)", "awk"]
    if check_type.startswith("http_"):
        script = f"result=$(curl -q -g -s -o /dev/null --max-time 5 --proto '=http,https' -w '%{{http_code}} %{{time_total}}' -- {value['url']}) || {{ {fail}; }}; read -r code seconds <<< \"$result\"; "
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
    if check_type == "log_recently_updated":
        script = f"$minutes={value['max_idle_minutes']}; if ($minutes -cnotmatch '^[1-9][0-9]{{0,8}}$') {{ throw 'invalid threshold' }}; "
        script += f"$file=Get-Item -LiteralPath {value['log_path']} -Force; if ($file -isnot [IO.FileInfo]) {{ throw 'not a file' }}; "
        script += "$stream=[IO.File]::Open($file.FullName,[IO.FileMode]::Open,[IO.FileAccess]::Read,([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)); $stream.Dispose(); "
        script += "$age=([DateTime]::UtcNow-$file.LastWriteTimeUtc).TotalSeconds; if ($age -ge 0 -and $age -le ([int64]$minutes)*60) { 'OK' } else { 'ERROR'; exit 1 }"
        return script, ["Get-Item", ".NET File"]
    if check_type == "icmp_alive":
        script = f"$ping=New-Object System.Net.NetworkInformation.Ping\ntry {{ $reply=$ping.Send({value['host']},5000); if ($reply.Status -eq 'Success') {{ 'OK' }} else {{ 'ERROR'; exit 1 }} }} finally {{ $ping.Dispose() }}"
        return script, [".NET Ping"]
    if check_type.startswith("tcp_connect_"):
        result = "'OK'" if check_type == "tcp_connect_status" else "[Math]::Max(0,$watch.ElapsedMilliseconds)"
        script = f"$client=New-Object Net.Sockets.TcpClient\n$watch=[Diagnostics.Stopwatch]::StartNew()\ntry {{ $task=$client.ConnectAsync({value['host']},[int]{value['port']}); if (-not $task.Wait(5000)) {{ throw 'timeout' }}; {result} }} finally {{ $client.Dispose(); $watch.Stop() }}"
        return script, [".NET TcpClient"]
    if check_type == "process_exists":
        if process_mode == "executable":
            script = f"if (Get-Process -Name ({value['process_name']}.Replace('.exe','').Split('|')) -ErrorAction SilentlyContinue) {{ 'OK' }} else {{ 'ERROR'; exit 1 }}"
            return script, ["Get-Process"]
        script = f"$marker={value['process_name']}\n$processes=Get-CimInstance Win32_Process\nif ($processes | Where-Object {{ $_.ProcessId -ne $PID -and "
        if process_mode == "executable":
            script += "($marker.Split('|') -contains $_.Name)"
        else:
            script += "($_.Name -in @('java.exe','javaw.exe')) -and (($_.CommandLine -split '\\s+') -contains $marker)"
        return script + " } | Select-Object -First 1) { 'OK' } else { 'ERROR'; exit 1 }", ["CIM Win32_Process"]
    if check_type.startswith("disk_"):
        script = f"$volumes=@(Get-Volume -FilePath (Get-Item -LiteralPath {value['mount_point']}).FullName); if ($volumes.Count -ne 1 -or $null -eq $volumes[0].Size -or $null -eq $volumes[0].SizeRemaining) {{ throw 'volume unavailable' }}; $volume=$volumes[0]; "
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
