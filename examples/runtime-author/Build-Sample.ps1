param(
    [Parameter(Mandatory)][string]$UeRoot,
    [Parameter(Mandatory)][string]$Repak,
    [Parameter(Mandatory)][string]$Output,
    [switch]$CookOwnedAssets,
    [string]$ImportSettings
)

$ErrorActionPreference = 'Stop'
$project = Join-Path $PSScriptRoot 'G2RuntimeAuthor.uproject'
$sdkRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$editor = (Resolve-Path -LiteralPath (Join-Path $UeRoot 'Engine/Binaries/Win64/UE4Editor-Cmd.exe')).Path
$repakExe = (Resolve-Path -LiteralPath $Repak).Path
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$source = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'g2mod.source.json') -Raw | ConvertFrom-Json
$settingsPath = $null
if ($ImportSettings) { $settingsPath = (Resolve-Path -LiteralPath $ImportSettings).Path }

Push-Location -LiteralPath $sdkRoot
try {
    $descriptor = python -B -m sdk.author_cli validate $PSScriptRoot
    if ($LASTEXITCODE -ne 0) { throw "Invalid author project: $descriptor" }
    $assets = ($descriptor | ConvertFrom-Json).assets
    $components = @($source.extensions.g2runtime.components | Where-Object { $_ })
    $packages = @($components | ForEach-Object {
        $component = $_
        $package = $component.class.Split('.')[0]
        if (!$package.StartsWith($assets.unrealRoot + '/', [StringComparison]::Ordinal)) {
            throw "Component package is outside the author namespace: $package"
        }
        $package
    } | Sort-Object -Unique)
    if (!$packages.Count -and !$CookOwnedAssets -and !$ImportSettings) {
        throw 'Choose -CookOwnedAssets or -ImportSettings for an art-only project'
    }
    if (Test-Path -LiteralPath $outputPath) { throw "Output already exists: $outputPath" }
    if ($ImportSettings) {
        $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
        if (!$settings.ImportGroups.Count) { throw 'ImportSettings requires at least one Unreal ImportGroups entry' }
        $inputRoot = Split-Path -Parent $settingsPath
        foreach ($group in $settings.ImportGroups) {
            $destination = [string]$group.DestinationPath
            $insideNamespace = $destination -ceq $assets.unrealRoot -or
                $destination.StartsWith($assets.unrealRoot + '/', [StringComparison]::Ordinal)
            if (!$insideNamespace -or $destination -cnotmatch '^/Game(?:/[A-Za-z0-9_]+)+$' -or !$group.Filenames.Count) {
                throw "Import group requires files and a destination inside the author namespace: $destination"
            }
            $group.Filenames = @($group.Filenames | ForEach-Object {
                $filename = [string]$_
                if (![IO.Path]::IsPathRooted($filename)) { $filename = Join-Path $inputRoot $filename }
                $file = Get-Item -LiteralPath $filename -ErrorAction Stop
                if ($file.PSIsContainer) { throw "Import filenames must name raw files: $filename" }
                $file.FullName
            })
            $group | Add-Member -NotePropertyName bReplaceExisting -NotePropertyValue $false -Force
        }
    }
    New-Item -ItemType Directory -Path $outputPath -ErrorAction Stop | Out-Null

    if ($ImportSettings) {
        $prepared = Join-Path $outputPath 'import-settings.json'
        $settings | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $prepared -Encoding utf8
        $importLog = Join-Path $outputPath 'import.log'
        $importArgs = @($project, '-run=ImportAssets', "-importsettings=$prepared",
            '-unattended', '-NoCrashDialog', '-NullRHI', '-nosourcecontrol', '-stdout', "-abslog=$importLog")
        & $editor @importArgs
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $importLog -PathType Leaf) -or
            (Select-String -LiteralPath $importLog -Pattern "LogAssetTools: Warning: Failed to import '" -Quiet)) {
            throw "UE asset import failed. See $importLog"
        }
    }

    # UE4.27 resolves the commandlet whitelist relative to the project directory.
    if ($components.Count) {
        $whitelistDir = Join-Path $PSScriptRoot 'Saved/G2SDK'
        New-Item -ItemType Directory -Path $whitelistDir -Force | Out-Null
        $whitelist = 'compile-' + [guid]::NewGuid().ToString('N') + '.txt'
        $components.class | ForEach-Object { $_ -creplace '_C$', '' } |
            Set-Content -LiteralPath (Join-Path $whitelistDir $whitelist) -Encoding ascii
        $compileLog = Join-Path $outputPath 'compile.log'
        $compileArgs = @($project, '-run=CompileAllBlueprints', "-WhitelistFile=Saved/G2SDK/$whitelist",
            '-unattended', '-NullRHI', '-stdout', '-FullStdOutLogOutput', "-abslog=$compileLog")
        & $editor @compileArgs
        if ($LASTEXITCODE -ne 0) { throw "UE Blueprint compile failed. See $compileLog" }
    }

    $cooked = Join-Path $outputPath 'cooked'
    $cookLog = Join-Path $outputPath 'cook.log'
    $cookArgs = @($project, '-run=Cook', '-TargetPlatform=WindowsNoEditor',
        '-unattended', '-unversioned', '-stdout', '-FullStdOutLogOutput',
        "-abslog=$cookLog", "-OutputDir=$cooked/[Platform]")
    if ($CookOwnedAssets -or $ImportSettings) {
        $cookArgs += "-COOKDIR=$($assets.unrealRoot)"
    } else {
        $cookArgs += '-cooksinglepackagenorefs'
        $cookArgs += @($packages | ForEach-Object { "-map=$_" })
    }
    & $editor @cookArgs
    if ($LASTEXITCODE -ne 0) { throw "UE cook failed. See $cookLog" }

    $stage = Join-Path $outputPath 'pak-input'
    $cookedContent = Join-Path $cooked 'WindowsNoEditor/G2RuntimeAuthor/Content'
    $cookedOwned = Join-Path $cookedContent $assets.unrealRoot.Substring('/Game/'.Length)
    $headers = @('.uasset', '.umap')
    $members = $headers + @('.uexp', '.ubulk', '.uptnl')
    $ownedFiles = @(Get-ChildItem -LiteralPath $cookedOwned -File -Recurse |
        Where-Object { $_.Extension -cin $members })
    if (!($ownedFiles | Where-Object { $_.Extension -cin $headers })) {
        throw "Cook produced no packages in the author namespace: $cookedOwned"
    }
    foreach ($package in $packages) {
        $relative = $package.Substring('/Game/'.Length)
        foreach ($extension in '.uasset', '.uexp') {
            if (!(Test-Path -LiteralPath (Join-Path $cookedContent ($relative + $extension)) -PathType Leaf)) {
                throw "Cook did not produce $package$extension"
            }
        }
    }
    foreach ($file in $ownedFiles) {
        $relative = $file.FullName.Substring($cookedContent.Length + 1)
        $destination = Join-Path $stage ('G2_depart/Content/' + $relative)
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force -ErrorAction Stop | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $destination -ErrorAction Stop
    }
    $pak = Join-Path $outputPath 'runtime-owned.pak'
    & $repakExe pack --version V11 --mount-point ../../../ $stage $pak
    if ($LASTEXITCODE -ne 0) { throw 'repak could not create the author Pak' }
    $g2mod = Join-Path $outputPath 'runtime-author.g2mod'
    python -B -m sdk.author_cli package $PSScriptRoot --pak $pak --repak $repakExe --output $g2mod
    if ($LASTEXITCODE -ne 0) { throw 'SDK could not create the author package' }
} finally {
    Pop-Location
}
