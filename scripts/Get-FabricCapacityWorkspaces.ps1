[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [guid]$CapacityId,

    [string]$TenantId,

    [string]$CsvPath
)

$ErrorActionPreference = 'Stop'

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI is required. Install it from https://aka.ms/installazurecliwindows and run az login --tenant <TENANT_ID>.'
}

$tokenArguments = @(
    'account', 'get-access-token',
    '--resource', 'https://api.fabric.microsoft.com',
    '--query', 'accessToken',
    '--output', 'tsv'
)
if ($TenantId) {
    $tokenArguments += @('--tenant', $TenantId)
}

$token = & az @tokenArguments
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($token -join ''))) {
    throw 'Could not obtain a Fabric access token. Run az login --tenant <TENANT_ID> and retry.'
}

$headers = @{ Authorization = "Bearer $($token -join '')" }
$baseUri = "https://api.fabric.microsoft.com/v1/admin/workspaces?capacityId=$CapacityId&state=Active"
$uri = $baseUri

$workspaces = @(
    do {
        $response = Invoke-RestMethod -Method Get -Uri $uri -Headers $headers -ErrorAction Stop
        $response.workspaces |
            Where-Object { $_.capacityId -eq $CapacityId.ToString() -and $_.state -eq 'Active' } |
            Select-Object id, name, state, capacityId

        $uri = $null
        if ($response.continuationToken) {
            $encodedToken = [uri]::EscapeDataString($response.continuationToken)
            $uri = "$baseUri&continuationToken=$encodedToken"
        }
        elseif ($response.continuationUri) {
            $nextUri = [uri]$response.continuationUri
            if ($nextUri.Scheme -ne 'https' -or
                $nextUri.Host -ne 'api.fabric.microsoft.com' -or
                $nextUri.AbsolutePath -ne '/v1/admin/workspaces') {
                throw 'The API returned an unexpected continuation URI.'
            }
            $uri = $nextUri.AbsoluteUri
        }
    } while ($uri)
)

if ($CsvPath) {
    if ($workspaces.Count -eq 0) {
        '"id","name","state","capacityId"' | Set-Content -LiteralPath $CsvPath -Encoding UTF8
    }
    else {
        $workspaces | Export-Csv -LiteralPath $CsvPath -NoTypeInformation -Encoding UTF8
    }
    Write-Host "CSV exported to: $CsvPath"
}

Write-Host "Active workspaces found: $($workspaces.Count)"
$workspaces
