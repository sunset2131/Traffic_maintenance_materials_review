param(
    [Parameter(Mandatory)][int]$Port,
    [Parameter(Mandatory)][int]$TimeoutSeconds,
    [Parameter(Mandatory)][string]$PidFile,
    [switch]$Frontend
)

$ErrorActionPreference = 'Stop'
$baseUrl = "http://127.0.0.1:$Port"
$serviceProcess = Get-Process -Id ([int](Get-Content -LiteralPath $PidFile -Raw)) -ErrorAction SilentlyContinue
if (-not $serviceProcess) { exit 1 }

function Invoke-LocalProbe {
    param([string]$Path, [switch]$Head)
    $request = [Net.WebRequest]::CreateHttp($baseUrl + $Path)
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = 2000
    $request.ReadWriteTimeout = 2000
    if ($Head) { $request.Method = 'HEAD' }
    $response = $request.GetResponse()
    try {
        $content = ''
        if (-not $Head) {
            $reader = [IO.StreamReader]::new($response.GetResponseStream())
            try { $content = $reader.ReadToEnd() } finally { $reader.Dispose() }
        }
        return @{
            StatusCode = [int]$response.StatusCode
            ContentType = $response.ContentType
            Content = $content
        }
    } finally {
        $response.Dispose()
    }
}

$deadline = [datetime]::UtcNow.AddSeconds($TimeoutSeconds)
do {
    if ($serviceProcess.HasExited) { exit 1 }
    try {
        $health = Invoke-LocalProbe '/api/health'
        $body = $health.Content | ConvertFrom-Json
        if ($health.StatusCode -eq 200 -and $body.service -eq 'regulatory-review' -and $body.status -eq 'ok') {
            if (-not $Frontend) { exit 0 }
            $page = Invoke-LocalProbe '/'
            $entry = [regex]::Match($page.Content, '<script\b[^>]*\bsrc=["''](/assets/[^"''\s]+)["'']')
            if ($page.StatusCode -eq 200 -and $page.ContentType -like 'text/html*' -and $entry.Success) {
                $asset = Invoke-LocalProbe $entry.Groups[1].Value -Head
                if ($asset.StatusCode -eq 200 -and $asset.ContentType -match '(?:javascript|ecmascript)') {
                    exit 0
                }
            }
        }
    } catch {
        if ($_.Exception.Response) { $_.Exception.Response.Dispose() }
    }
    Start-Sleep -Milliseconds 500
} while ([datetime]::UtcNow -lt $deadline)
exit 1
