# Looks at this PC's graphics card and says which AI model suits it. It only reads; it changes and sends nothing.
$class = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
$memory = @{}
Get-ChildItem $class -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
    $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
    # Windows' usual figure stops at 4 GB, so use the one the driver wrote down
    if ($p.DriverDesc -and $p.'HardwareInformation.qwMemorySize') {
        $memory[$p.DriverDesc] = [math]::Round([double]$p.'HardwareInformation.qwMemorySize' / 1GB, 1)
    }
}
$makers = @{ '10DE' = 'NVIDIA'; '1002' = 'AMD'; '8086' = 'Intel' }
$best = $null
$broken = $null
Write-Host ''
Write-Host 'Graphics in this PC:'
foreach ($card in Get-CimInstance Win32_VideoController) {
    if ($card.PNPDeviceID -notmatch '^PCI\\VEN_([0-9A-F]{4})') { continue }
    $maker = $makers[$Matches[1]]
    if (-not $maker) { continue }
    if ($card.Name -like 'Microsoft Basic*' -or $card.ConfigManagerErrorCode) {
        $broken = $maker
        Write-Host "  $maker card - its driver is missing or not working"
        continue
    }
    $gb = $memory[$card.Name]
    if ($gb) { Write-Host "  $($card.Name) - $gb GB of its own memory" } else { Write-Host "  $($card.Name)" }
    if ($gb -and (-not $best -or $gb -gt $best.GB)) { $best = @{ Name = $card.Name; GB = $gb } }
}
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Write-Host "  Main memory: $ram GB"
Write-Host ''
if ($broken) {
    Write-Host "Install the $broken driver first: get it from the $broken or PC maker's website, restart, and run this again."
    Write-Host ''
}
# The least memory each model needs, measured with Plane cut off, plus some room for Windows
$advice = @(
    @{ GB = 9.5; Model = 'google/gemma-4-12b-qat'; Size = '7.2 GB' },
    @{ GB = 7.5; Model = 'qwen3.5-9b'; Size = '6.6 GB' },
    @{ GB = 5; Model = 'qwen3.5-4b'; Size = '3.4 GB' }
)
$pick = $null
if ($best) { $pick = $advice | Where-Object { $best.GB -ge $_.GB } | Select-Object -First 1 }
if ($pick) {
    Write-Host "Suggested model: $($pick.Model) (a download of about $($pick.Size))"
    Write-Host "It should fit on your $($best.Name)."
} elseif (-not $broken) {
    Write-Host 'No graphics card here has enough memory of its own for the models we tested.'
    Write-Host 'A local AI model would probably be too slow on this PC. The other checks work without one.'
}
Write-Host ''
$lms = Join-Path $env:USERPROFILE '.lmstudio\bin\lms.exe'
if (Test-Path $lms) { Write-Host 'LM Studio: installed' } else { Write-Host 'LM Studio: not found. Get it from https://lmstudio.ai' }
try {
    $models = (Invoke-RestMethod 'http://127.0.0.1:1234/api/v0/models' -TimeoutSec 5).data | Where-Object { $_.type -eq 'vlm' }
    Write-Host 'Its local server: on'
    Write-Host "Downloaded models that can look at pictures: $(@($models).Count)"
} catch { Write-Host 'Its local server: off. Turn it on in LM Studio before you use the check.' }
Write-Host ''
