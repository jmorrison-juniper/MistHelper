#!/usr/bin/env pwsh

# Consolidated prerequisite checking script (PowerShell)
#
# This script provides unified prerequisite checking for Spec-Driven Development workflow.
# It replaces the functionality previously spread across multiple scripts.
#
# Usage: ./check-prerequisites.ps1 [OPTIONS]
#
# OPTIONS:
#   -Json               Output in JSON format
#   -RequireSpec        Require spec.md to exist (for analysis phase)
#   -RequireTasks       Require tasks.md to exist (for implementation phase)
#   -IncludeTasks       Include tasks.md in AVAILABLE_DOCS list
#   -PathsOnly          Only output path variables (no validation)
#   -Template NAME      Include composed template content in JSON output
#   -Help, -h           Show help message

[CmdletBinding()]
param(
    [switch]$Json,
    [switch]$RequireSpec,
    [switch]$RequireTasks,
    [switch]$IncludeTasks,
    [switch]$PathsOnly,
    [string]$Template,
    [switch]$Help
)

$ErrorActionPreference = 'Stop'

# Show help if requested
if ($Help) {
    Write-Output @"
Usage: check-prerequisites.ps1 [OPTIONS]

Consolidated prerequisite checking for Spec-Driven Development workflow.

OPTIONS:
  -Json               Output in JSON format
  -RequireSpec        Require spec.md to exist (for analysis phase)
  -RequireTasks       Require tasks.md to exist (for implementation phase)
  -IncludeTasks       Include tasks.md in AVAILABLE_DOCS list
  -PathsOnly          Only output path variables (no prerequisite validation)
  -Template NAME      Include composed template content in JSON output
  -Help, -h           Show this help message

EXAMPLES:
  # Check task prerequisites (plan.md required)
  .\check-prerequisites.ps1 -Json

  # Check implementation prerequisites (plan.md + tasks.md required)
  .\check-prerequisites.ps1 -Json -RequireTasks -IncludeTasks

  # Get feature paths only (no validation)
  .\check-prerequisites.ps1 -PathsOnly

"@
    exit 0
}

# Source common functions
. "$PSScriptRoot/common.ps1"

function Get-FeatureRelativePath {
    <#
    .SYNOPSIS
    Return the path of a feature document relative to the feature directory.

    .DESCRIPTION
    Windows PowerShell 5.1 runs on the .NET Framework, which has no
    [System.IO.Path]::GetRelativePath method (issue #5638). Each document path
    comes from Join-Path below FEATURE_DIR, so this helper removes that prefix.
    It refuses a path outside FEATURE_DIR, so the result never holds a '..' part.
    #>
    param([string]$FeatureDir, [string]$Path)
    Write-Verbose ('Resolving the feature document path {0}' -f $Path)  # Report the action on a stream that is silent by default, so stdout stays JSON.
    $separator = [IO.Path]::DirectorySeparatorChar  # Keep the platform separator that GetRelativePath returned: '\' on Windows, '/' on Linux.
    $base = [IO.Path]::GetFullPath($FeatureDir).TrimEnd($separator, [IO.Path]::AltDirectorySeparatorChar)  # Accept a feature directory with or without a trailing separator.
    $fullPath = [IO.Path]::GetFullPath($Path)  # Normalize the document path the same way as the feature directory.
    $prefix = $base + $separator  # Match a whole directory name, so 'feature-2' never matches 'feature'.
    if (-not $fullPath.StartsWith($prefix, [StringComparison]::Ordinal)) {  # Refuse a document outside the selected feature directory.
        throw ('Feature document is outside the feature directory: {0}. Examined 1 document path.' -f $fullPath)  # Stop before the JSON can list an escaped path.
    }
    $relative = $fullPath.Substring($prefix.Length)  # Keep only the part below the feature directory.
    Write-Debug ('Resolved the feature document path {0}' -f $relative)  # Summarize the result on a stream that is silent by default.
    return $relative  # Give the caller the value that AVAILABLE_DOCS lists.
}

# Get feature paths.
# Every prerequisite inspection is read-only, including task and analysis checks.
$paths = Get-FeaturePathsEnv -NoPersist

# If paths-only mode, output paths and exit (no validation)
if ($PathsOnly) {
    if ($Json) {
        [PSCustomObject]@{
            REPO_ROOT    = $paths.REPO_ROOT
            BRANCH       = $paths.CURRENT_BRANCH
            FEATURE_DIR  = $paths.FEATURE_DIR
            FEATURE_SPEC = $paths.FEATURE_SPEC
            IMPL_PLAN    = $paths.IMPL_PLAN
            TASKS        = $paths.TASKS
        } | ConvertTo-AsciiJson
    } else {
        Write-Output "REPO_ROOT: $($paths.REPO_ROOT)"
        Write-Output "BRANCH: $($paths.CURRENT_BRANCH)"
        Write-Output "FEATURE_DIR: $($paths.FEATURE_DIR)"
        Write-Output "FEATURE_SPEC: $($paths.FEATURE_SPEC)"
        Write-Output "IMPL_PLAN: $($paths.IMPL_PLAN)"
        Write-Output "TASKS: $($paths.TASKS)"
    }
    exit 0
}

# Validate required directories and files
if (-not (Test-Path -LiteralPath $paths.FEATURE_DIR -PathType Container)) {
    [Console]::Error.WriteLine("ERROR: Feature directory not found: $($paths.FEATURE_DIR)")
    $specifyCommand = '/speckit-specify'
    [Console]::Error.WriteLine("Run $specifyCommand first to create the feature structure.")
    exit 1
}

if (-not (Test-Path -LiteralPath $paths.IMPL_PLAN -PathType Leaf)) {
    [Console]::Error.WriteLine("ERROR: plan.md not found in $($paths.FEATURE_DIR)")
    $planCommand = '/speckit-plan'
    [Console]::Error.WriteLine("Run $planCommand first to create the implementation plan.")
    exit 1
}

if ((Get-Item -LiteralPath $paths.IMPL_PLAN).Length -eq 0) {
    [Console]::Error.WriteLine("ERROR: plan.md is empty in $($paths.FEATURE_DIR)")
    $planCommand = '/speckit-plan'
    [Console]::Error.WriteLine(
        "Populate it, or remove the empty file and rerun $planCommand with a valid plan template."
    )
    exit 1
}

# Check for spec.md if required
if ($RequireSpec -and -not (Test-Path -LiteralPath $paths.FEATURE_SPEC -PathType Leaf)) {
    [Console]::Error.WriteLine("ERROR: spec.md not found in $($paths.FEATURE_DIR)")
    $specifyCommand = '/speckit-specify'
    [Console]::Error.WriteLine("Run $specifyCommand first to create the feature specification.")
    exit 1
}

# Check for tasks.md if required
if ($RequireTasks -and -not (Test-Path -LiteralPath $paths.TASKS -PathType Leaf)) {
    [Console]::Error.WriteLine("ERROR: tasks.md not found in $($paths.FEATURE_DIR)")
    $tasksCommand = '/speckit-tasks'
    [Console]::Error.WriteLine("Run $tasksCommand first to create the task list.")
    exit 1
}

# Build list of available documents
$docs = @()  # Start an empty list, so JSON output holds an empty array when no document exists.

# Always check these optional docs
if (Test-Path $paths.RESEARCH) { $docs += Get-FeatureRelativePath -FeatureDir $paths.FEATURE_DIR -Path $paths.RESEARCH }  # List the research notes when they exist.
if (Test-Path $paths.DATA_MODEL) { $docs += Get-FeatureRelativePath -FeatureDir $paths.FEATURE_DIR -Path $paths.DATA_MODEL }  # List the data model when it exists.

# Check contracts directory (only if it exists and has files)
if ((Test-Path $paths.CONTRACTS_DIR) -and (Get-ChildItem -Path $paths.CONTRACTS_DIR -ErrorAction SilentlyContinue | Select-Object -First 1)) {  # An empty contracts folder is not a document.
    $docs += Get-FeatureRelativePath -FeatureDir $paths.FEATURE_DIR -Path $paths.CONTRACTS_DIR  # List the contracts folder as one entry.
}

if (Test-Path $paths.QUICKSTART) { $docs += Get-FeatureRelativePath -FeatureDir $paths.FEATURE_DIR -Path $paths.QUICKSTART }  # List the quickstart guide when it exists.

# Include tasks.md if requested and it exists
if ($IncludeTasks -and (Test-Path -LiteralPath $paths.TASKS)) {  # The implementation phase asks for the task list too.
    $docs += 'tasks.md'  # The task list always sits at the feature root.
}

$templateContent = $null
if ($Template) {
    $templateContent = Resolve-TemplateContent -TemplateName $Template -RepoRoot $paths.REPO_ROOT
    if ($null -eq $templateContent) {
        [Console]::Error.WriteLine("ERROR: Could not resolve required $Template from the template override stack for $($paths.REPO_ROOT)")
        exit 1
    }
}

# Output results
if ($Json) {
    # JSON output
    $result = [ordered]@{
        FEATURE_DIR = $paths.FEATURE_DIR
        AVAILABLE_DOCS = $docs
    }
    if ($Template) {
        $result.TEMPLATE_CONTENT = $templateContent
    }
    [PSCustomObject]$result | ConvertTo-AsciiJson
} else {
    # Text output
    Write-Output "FEATURE_DIR:$($paths.FEATURE_DIR)"
    Write-Output "AVAILABLE_DOCS:"

    # Show status of each potential document.
    # These helpers report their line with Write-Output and ALSO return a
    # bool, both on the Success stream, so 'Out-Null' discarded the report
    # line along with the return value and left AVAILABLE_DOCS empty. Drop
    # only the boolean so the per-document lines reach stdout like the
    # bash and Python twins.
    Test-FileExists -Path $paths.RESEARCH -Description 'research.md' | Where-Object { $_ -isnot [bool] }
    Test-FileExists -Path $paths.DATA_MODEL -Description 'data-model.md' | Where-Object { $_ -isnot [bool] }
    Test-DirHasFiles -Path $paths.CONTRACTS_DIR -Description 'contracts/' | Where-Object { $_ -isnot [bool] }
    Test-FileExists -Path $paths.QUICKSTART -Description 'quickstart.md' | Where-Object { $_ -isnot [bool] }

    if ($IncludeTasks) {
        Test-FileExists -Path $paths.TASKS -Description 'tasks.md' | Where-Object { $_ -isnot [bool] }
    }
}
