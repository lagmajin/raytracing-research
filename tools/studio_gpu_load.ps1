# Observe external contention without retaining application names or process IDs.
param([ValidateRange(1,86400)][int]$Samples=120, [string]$LabelFile)
$ErrorActionPreference = 'Stop'
for ($i=0; $i -lt $Samples; ++$i) {
    $label = if ($LabelFile) {Get-Content -LiteralPath $LabelFile -TotalCount 1} else {''}
    if ($label -eq 'done') {break}
    # Refresh wildcard instances every interval so newly started draws are visible.
    $render = @(Get-Process -Name rt_dxr,rt_nri_vk_gbuffer_probe -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty Id)
    $read = Get-Counter '\GPU Engine(*)\Utilization Percentage' -ErrorAction SilentlyContinue
    if (!$read) {throw 'GPU engine performance counters unavailable'}
    $totals = @{}
    foreach ($c in $read.CounterSamples) {
        if ($c.Status -gt 1 -or $c.InstanceName -notmatch '^pid_(\d+)_(luid_.+_eng_\d+_engtype_3d)$') {continue}
        $engine=$Matches[2]
        if (!$totals.ContainsKey($engine)) {$totals[$engine]=@(0.0,0.0)}
        $bucket = [int]($render -notcontains [int]$Matches[1])
        $totals[$engine][$bucket] += [math]::Max(0.0,$c.CookedValue)
    }
    foreach ($engine in $totals.Keys) {
        $values=$totals[$engine]
        [pscustomobject]@{
            time=$read.Timestamp.ToString('o')
            label=$label
            engine=$engine
            renderer=[math]::Round($values[0],2)
            other=[math]::Round($values[1],2)
        }
    }
}
