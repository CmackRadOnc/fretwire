<#
.SYNOPSIS
Fretwire's dependency-free parametric instrument layout engine.

.DESCRIPTION
Resolves guitar and bass presets or JSON specifications into deterministic JSON,
Fusion 360 user-parameter CSV, or a readable parameter list.
#>
[CmdletBinding()]
param(
    [string]$Spec,
    [string]$Preset = "strat",
    [string]$BodyProfile,
    [string]$HeadstockProfile,
    [double]$ScaleLength,
    [double]$NutWidth,
    [double]$BridgeSpacing,
    [int]$Strings,
    [int]$FretCount,
    [int]$NeckJointFret,
    [ValidateSet("json", "fusion", "csv")]
    [string]$Format = "json"
)

$MaxStringCount = 24
$MaxFretCount = 48

function Convert-ToData {
    param([Parameter(ValueFromPipeline = $true)]$Value)

    if ($null -eq $Value) {
        return $null
    }

    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $result = [ordered]@{}
        foreach ($property in $Value.PSObject.Properties) {
            $result[$property.Name] = Convert-ToData $property.Value
        }
        return $result
    }

    if ($Value -is [System.Collections.IDictionary]) {
        $result = [ordered]@{}
        foreach ($key in $Value.Keys) {
            $result[$key] = Convert-ToData $Value[$key]
        }
        return $result
    }

    if ($Value -is [System.Collections.IEnumerable] -and -not ($Value -is [string])) {
        $items = @()
        foreach ($item in $Value) {
            $items += ,(Convert-ToData $item)
        }
        return $items
    }

    return $Value
}

function Get-JsonData {
    param([string]$Path)

    $raw = Get-Content -Raw -Path $Path
    return Convert-ToData (ConvertFrom-Json $raw)
}

function Merge-Hashtable {
    param(
        [System.Collections.IDictionary]$Base,
        [System.Collections.IDictionary]$Overrides
    )

    $merged = [ordered]@{}
    foreach ($key in $Base.Keys) {
        $merged[$key] = $Base[$key]
    }

    foreach ($key in $Overrides.Keys) {
        $baseValue = $merged[$key]
        $overrideValue = $Overrides[$key]
        if (($baseValue -is [System.Collections.IDictionary]) -and ($overrideValue -is [System.Collections.IDictionary])) {
            $merged[$key] = Merge-Hashtable $baseValue $overrideValue
        }
        else {
            $merged[$key] = $overrideValue
        }
    }

    return $merged
}

function Round-Dim {
    param([double]$Value)
    return [math]::Round($Value, 4)
}

function Get-DampedScaleRatio {
    param(
        [double]$ScaleRatio,
        [double]$SoftLimitUp,
        [double]$SoftLimitDown,
        [double]$Damping
    )

    if ($ScaleRatio -gt $SoftLimitUp) {
        return $SoftLimitUp + (($ScaleRatio - $SoftLimitUp) * $Damping)
    }
    if ($ScaleRatio -lt $SoftLimitDown) {
        return $SoftLimitDown + (($ScaleRatio - $SoftLimitDown) * $Damping)
    }
    return $ScaleRatio
}

function Get-BlendedScale {
    param(
        [double]$ScaleRatio,
        [double]$Weight
    )

    return 1.0 + ($Weight * ($ScaleRatio - 1.0))
}

function Get-FretPosition {
    param(
        [double]$ScaleLengthIn,
        [int]$FretNumber
    )

    return $ScaleLengthIn - ($ScaleLengthIn / [math]::Pow(2, ($FretNumber / 12.0)))
}

function Test-IsNumericValue {
    param($Value)

    return (
        $Value -is [byte] -or
        $Value -is [sbyte] -or
        $Value -is [int16] -or
        $Value -is [uint16] -or
        $Value -is [int32] -or
        $Value -is [uint32] -or
        $Value -is [int64] -or
        $Value -is [uint64] -or
        $Value -is [single] -or
        $Value -is [double] -or
        $Value -is [decimal]
    )
}

function Assert-FiniteNumber {
    param(
        $Value,
        [string]$FieldName,
        [switch]$Positive
    )

    if ($Value -is [bool] -or -not (Test-IsNumericValue $Value)) {
        throw "'$FieldName' must be a number."
    }
    $number = [double]$Value
    if ([double]::IsNaN($number) -or [double]::IsInfinity($number)) {
        throw "'$FieldName' must be finite."
    }
    if ($Positive -and $number -le 0) {
        throw "'$FieldName' must be greater than zero."
    }
}

function Assert-IntegerValue {
    param(
        $Value,
        [string]$FieldName,
        [int]$Minimum,
        [int]$Maximum = [int]::MaxValue
    )

    Assert-FiniteNumber -Value $Value -FieldName $FieldName
    $number = [double]$Value
    if ($number -ne [math]::Truncate($number)) {
        throw "'$FieldName' must be an integer."
    }
    if ($number -lt $Minimum) {
        $qualifier = if ($Minimum -eq 1) { "greater than zero" } else { "at least $Minimum" }
        throw "'$FieldName' must be $qualifier."
    }
    if ($number -gt $Maximum) {
        throw "'$FieldName' must not exceed $Maximum."
    }
}

function Assert-DimensionMap {
    param(
        $Values,
        [string]$FieldName
    )

    if (-not ($Values -is [System.Collections.IDictionary]) -or $Values.Count -eq 0) {
        throw "'$FieldName' must be a non-empty object of dimensions."
    }
    foreach ($key in $Values.Keys) {
        Assert-FiniteNumber -Value $Values[$key] -FieldName "$FieldName.$key" -Positive
    }
}

function Assert-WeightMap {
    param(
        $Values,
        [string]$FieldName
    )

    if (-not ($Values -is [System.Collections.IDictionary])) {
        throw "'$FieldName' must be an object of scaling weights."
    }
    foreach ($key in $Values.Keys) {
        Assert-FiniteNumber -Value $Values[$key] -FieldName "$FieldName.$key"
        $weight = [double]$Values[$key]
        if ($weight -lt 0 -or $weight -gt 1) {
            throw "'$FieldName.$key' must be between 0 and 1 inclusive."
        }
    }
}

function Get-ReferenceDimensionKey {
    param(
        [string]$ProfileType,
        [string]$Anchor
    )

    switch ("${ProfileType}:$Anchor") {
        "body:heel_width" { return "heel_width_in" }
        "body:upper_bout" { return "upper_bout_in" }
        "body:waist" { return "waist_in" }
        "body:lower_bout" { return "lower_bout_in" }
        "headstock:nut_width" { return "nut_width_in" }
        "headstock:headstock_width" { return "headstock_width_in" }
        default { throw "Unknown profile anchor '$Anchor' for '$ProfileType'." }
    }
}

function Assert-ProfileDefinition {
    param(
        $Profile,
        [string]$ProfileType
    )

    if (-not ($Profile -is [System.Collections.IDictionary])) {
        throw "The $ProfileType profile must be an object."
    }
    $references = $Profile["reference_dimensions"]
    Assert-DimensionMap -Values $references -FieldName "$ProfileType profile reference_dimensions"

    $points = $Profile["points"]
    if ($null -eq $points -or $points -is [string] -or -not ($points -is [System.Collections.IEnumerable]) -or @($points).Count -eq 0) {
        throw "The $ProfileType profile must contain at least one point."
    }

    $names = @{}
    $index = 0
    foreach ($point in $points) {
        $pointLabel = "$ProfileType profile point $index"
        if (-not ($point -is [System.Collections.IDictionary])) {
            throw "$pointLabel must be an object."
        }
        $name = $point["name"]
        if (-not ($name -is [string]) -or [string]::IsNullOrWhiteSpace($name)) {
            throw "$pointLabel must have a non-empty 'name'."
        }
        if ($names.ContainsKey($name)) {
            throw "The $ProfileType profile repeats point name '$name'."
        }
        $names[$name] = $true

        $anchor = $point["x_anchor"]
        if (-not ($anchor -is [string]) -or [string]::IsNullOrWhiteSpace($anchor)) {
            throw "$pointLabel must have a valid 'x_anchor'."
        }
        $referenceKey = Get-ReferenceDimensionKey -ProfileType $ProfileType -Anchor $anchor
        if (-not $references.Contains($referenceKey)) {
            throw "$pointLabel requires reference dimension '$referenceKey'."
        }
        Assert-FiniteNumber -Value $point["x_in"] -FieldName "$pointLabel.x_in"
        Assert-FiniteNumber -Value $point["y_in"] -FieldName "$pointLabel.y_in"
        if ([double]$point["x_in"] -lt 0) {
            throw "'$pointLabel.x_in' must be zero or greater."
        }
        $index += 1
    }
}

function Assert-ResolvedProfilePoints {
    param(
        [System.Collections.IDictionary]$Points,
        [string]$ProfileType
    )

    if ($null -eq $Points -or $Points.Count -eq 0) {
        throw "The resolved $ProfileType profile has no points."
    }
    foreach ($pointName in $Points.Keys) {
        $point = $Points[$pointName]
        Assert-FiniteNumber -Value $point["x_in"] -FieldName "resolved $ProfileType point '$pointName'.x_in"
        Assert-FiniteNumber -Value $point["y_in"] -FieldName "resolved $ProfileType point '$pointName'.y_in"
        if ([double]$point["x_in"] -lt 0) {
            throw "Resolved $ProfileType point '$pointName' has a negative x coordinate."
        }
    }
}

function Get-ProfileData {
    param(
        [System.Collections.IDictionary]$Profiles,
        [string]$ProfileKey,
        [string]$ProfileType
    )

    if ([string]::IsNullOrWhiteSpace($ProfileKey)) {
        throw "The $ProfileType profile name must be a non-empty string."
    }
    if (-not $Profiles.Contains($ProfileKey)) {
        $valid = ($Profiles.Keys | Sort-Object) -join ", "
        throw "Unknown $ProfileType profile '$ProfileKey'. Available profiles: $valid"
    }

    $profile = $Profiles[$ProfileKey]
    Assert-ProfileDefinition -Profile $profile -ProfileType $ProfileType
    return $profile
}

function Resolve-ProfilePoints {
    param(
        [System.Collections.IDictionary]$Profiles,
        [string]$ProfileKey,
        [string]$ProfileType,
        [System.Collections.IDictionary]$ActualAnchors,
        [double]$YScale
    )

    $profile = Get-ProfileData -Profiles $Profiles -ProfileKey $ProfileKey -ProfileType $ProfileType
    $reference = $profile["reference_dimensions"]
    Assert-FiniteNumber -Value $YScale -FieldName "$ProfileType profile y scale" -Positive
    foreach ($anchorName in $ActualAnchors.Keys) {
        Assert-FiniteNumber -Value $ActualAnchors[$anchorName] -FieldName "$ProfileType profile anchor '$anchorName'" -Positive
    }
    $resolvedPoints = [ordered]@{}

    foreach ($point in $profile["points"]) {
        $pointName = [string]$point["name"]
        $anchor = [string]$point["x_anchor"]
        $referenceKey = Get-ReferenceDimensionKey -ProfileType $ProfileType -Anchor $anchor
        if (-not $ActualAnchors.Contains($anchor)) {
            throw "The $ProfileType profile requires missing anchor '$anchor'."
        }
        $xScale = [double]$ActualAnchors[$anchor] / [double]$reference[$referenceKey]
        $resolvedX = [double]$point["x_in"] * $xScale
        $resolvedY = [double]$point["y_in"] * $YScale
        Assert-FiniteNumber -Value $resolvedX -FieldName "resolved $ProfileType point '$pointName'.x_in"
        Assert-FiniteNumber -Value $resolvedY -FieldName "resolved $ProfileType point '$pointName'.y_in"
        $resolvedPoints[$pointName] = [ordered]@{
            x_in = Round-Dim $resolvedX
            y_in = Round-Dim $resolvedY
        }
    }

    Assert-ResolvedProfilePoints -Points $resolvedPoints -ProfileType $ProfileType
    return [ordered]@{
        profile = $ProfileKey
        points = $resolvedPoints
    }
}

function Convert-ToPascalToken {
    param([string]$Name)

    if ([string]::IsNullOrEmpty($Name)) {
        return $Name
    }

    return $Name.Substring(0, 1).ToUpper() + $Name.Substring(1)
}

function Resolve-Instrument {
    param(
        [System.Collections.IDictionary]$SpecRequest,
        [System.Collections.IDictionary]$PresetData,
        [System.Collections.IDictionary]$ShapeProfiles
    )

    $defaults = $PresetData["defaults"]
    $presets = $PresetData["presets"]
    $presetKey = if ($SpecRequest.Contains("preset")) { $SpecRequest["preset"] } else { "strat" }

    if (-not ($presetKey -is [string]) -or [string]::IsNullOrWhiteSpace($presetKey)) {
        throw "'preset' must be a non-empty string."
    }
    if (-not $presets.Contains($presetKey)) {
        $valid = ($presets.Keys | Sort-Object) -join ", "
        throw "Unknown preset '$presetKey'. Available presets: $valid"
    }

    $preset = $presets[$presetKey]
    $resolved = Merge-Hashtable $preset $SpecRequest

    $bodyWeights = Merge-Hashtable $defaults["body_scaling_weights"] $(if ($resolved.Contains("body_scaling_weights")) { $resolved["body_scaling_weights"] } else { @{} })
    $neckWeights = Merge-Hashtable $defaults["neck_scaling_weights"] $(if ($resolved.Contains("neck_scaling_weights")) { $resolved["neck_scaling_weights"] } else { @{} })
    $bodyBase = Merge-Hashtable $preset["body_base"] $(if ($resolved.Contains("body_base_overrides")) { $resolved["body_base_overrides"] } else { @{} })
    $neckBase = Merge-Hashtable $preset["neck_base"] $(if ($resolved.Contains("neck_base_overrides")) { $resolved["neck_base_overrides"] } else { @{} })

    Assert-FiniteNumber -Value $resolved["scale_length_in"] -FieldName "scale_length_in" -Positive
    Assert-FiniteNumber -Value $resolved["nut_width_in"] -FieldName "nut_width_in" -Positive
    Assert-FiniteNumber -Value $resolved["bridge_string_spacing_in"] -FieldName "bridge_string_spacing_in" -Positive
    Assert-IntegerValue -Value $resolved["strings"] -FieldName "strings" -Minimum 1 -Maximum $MaxStringCount
    Assert-IntegerValue -Value $resolved["fret_count"] -FieldName "fret_count" -Minimum 1 -Maximum $MaxFretCount

    $fretCountValue = [int]$resolved["fret_count"]
    Assert-IntegerValue -Value $resolved["neck_joint_fret"] -FieldName "neck_joint_fret" -Minimum 0 -Maximum $fretCountValue

    $scaleLengthIn = [double]$resolved["scale_length_in"]
    $nutWidthIn = [double]$resolved["nut_width_in"]
    $bridgeStringSpacingIn = [double]$resolved["bridge_string_spacing_in"]
    $stringCountValue = [int]$resolved["strings"]
    $neckJointFretValue = [int]$resolved["neck_joint_fret"]

    if ((Round-Dim $scaleLengthIn) -le 0) {
        throw "'scale_length_in' is too small at four-decimal precision."
    }
    if ((Round-Dim $nutWidthIn) -le 0) {
        throw "'nut_width_in' is too small at four-decimal precision."
    }
    if ((Round-Dim $bridgeStringSpacingIn) -le 0) {
        throw "'bridge_string_spacing_in' is too small at four-decimal precision."
    }

    Assert-FiniteNumber -Value $preset["scale_length_in"] -FieldName "preset '$presetKey'.scale_length_in" -Positive
    Assert-DimensionMap -Values $bodyBase -FieldName "body_base"
    Assert-DimensionMap -Values $neckBase -FieldName "neck_base"
    Assert-WeightMap -Values $bodyWeights -FieldName "body_scaling_weights"
    Assert-WeightMap -Values $neckWeights -FieldName "neck_scaling_weights"

    Assert-FiniteNumber -Value $defaults["scale_soft_limit_up"] -FieldName "defaults.scale_soft_limit_up" -Positive
    Assert-FiniteNumber -Value $defaults["scale_soft_limit_down"] -FieldName "defaults.scale_soft_limit_down" -Positive
    Assert-FiniteNumber -Value $defaults["scale_post_limit_damping"] -FieldName "defaults.scale_post_limit_damping"
    $softLimitUp = [double]$defaults["scale_soft_limit_up"]
    $softLimitDown = [double]$defaults["scale_soft_limit_down"]
    $damping = [double]$defaults["scale_post_limit_damping"]
    if ($softLimitDown -gt $softLimitUp) {
        throw "'defaults.scale_soft_limit_down' must not exceed scale_soft_limit_up."
    }
    if ($damping -lt 0 -or $damping -gt 1) {
        throw "'defaults.scale_post_limit_damping' must be between 0 and 1 inclusive."
    }

    $bodyProfileKey = [string]$resolved["body_profile"]
    $headstockProfileKey = [string]$resolved["headstock_profile"]
    $bodyProfile = Get-ProfileData `
        -Profiles $ShapeProfiles["body_profiles"] `
        -ProfileKey $bodyProfileKey `
        -ProfileType "body"
    $headstockProfile = Get-ProfileData `
        -Profiles $ShapeProfiles["headstock_profiles"] `
        -ProfileKey $headstockProfileKey `
        -ProfileType "headstock"

    $rawScaleRatio = $scaleLengthIn / [double]$preset["scale_length_in"]
    $dampedRatio = Get-DampedScaleRatio `
        -ScaleRatio $rawScaleRatio `
        -SoftLimitUp $softLimitUp `
        -SoftLimitDown $softLimitDown `
        -Damping $damping
    Assert-FiniteNumber -Value $rawScaleRatio -FieldName "raw_scale_ratio" -Positive
    Assert-FiniteNumber -Value $dampedRatio -FieldName "damped_scale_ratio" -Positive

    $body = [ordered]@{}
    foreach ($key in $bodyBase.Keys) {
        $weight = [double]$bodyWeights[$key]
        $body[$key] = Round-Dim ([double]$bodyBase[$key] * (Get-BlendedScale -ScaleRatio $dampedRatio -Weight $weight))
    }

    $neck = [ordered]@{}
    foreach ($key in $neckBase.Keys) {
        $weight = [double]$neckWeights[$key]
        $neck[$key] = Round-Dim ([double]$neckBase[$key] * (Get-BlendedScale -ScaleRatio $dampedRatio -Weight $weight))
    }

    Assert-DimensionMap -Values $body -FieldName "resolved body dimensions"
    Assert-DimensionMap -Values $neck -FieldName "resolved neck dimensions"
    if ($nutWidthIn -gt [double]$neck["heel_width_in"]) {
        throw "'nut_width_in' must not exceed the resolved heel width."
    }
    if ($nutWidthIn -gt [double]$neck["headstock_width_in"]) {
        throw "'nut_width_in' must not exceed the resolved headstock width."
    }
    if ($bridgeStringSpacingIn -ge [double]$body["lower_bout_in"]) {
        throw "'bridge_string_spacing_in' must be smaller than the resolved lower bout."
    }

    $fretPositions = [ordered]@{}
    $previousPosition = 0.0
    for ($fretNumber = 1; $fretNumber -le $fretCountValue; $fretNumber++) {
        $fretKey = "fret_{0:d2}_in" -f $fretNumber
        $position = Round-Dim (Get-FretPosition -ScaleLengthIn $scaleLengthIn -FretNumber $fretNumber)
        Assert-FiniteNumber -Value $position -FieldName $fretKey -Positive
        if ($position -le $previousPosition) {
            throw "'scale_length_in' is too small to produce distinct fret positions at four-decimal precision."
        }
        if ($position -ge (Round-Dim $scaleLengthIn)) {
            throw "'$fretKey' must remain below the scale length."
        }
        $fretPositions[$fretKey] = $position
        $previousPosition = $position
    }

    $neckJointFromNut = Round-Dim (Get-FretPosition -ScaleLengthIn $scaleLengthIn -FretNumber $neckJointFretValue)
    $twelfthFret = if ($fretCountValue -ge 12) { $fretPositions["fret_12_in"] } else { $null }

    $notes = @()
    if ([math]::Abs($rawScaleRatio - $dampedRatio) -gt 0.01) {
        $notes += "Body growth has been softened past the ratio limit so long-scale variants stay visually believable."
    }
    if ($rawScaleRatio -ge 1.2) {
        $notes += "Check upper-horn balance with a printout or mockup before freezing the outline."
    }
    if ($bridgeStringSpacingIn -gt 2.3) {
        $notes += "Wide bridge spacing may need a larger lower bout or a wider bridge placement zone."
    }

    $bodyPointSet = Resolve-ProfilePoints `
        -Profiles $ShapeProfiles["body_profiles"] `
        -ProfileKey $bodyProfileKey `
        -ProfileType "body" `
        -ActualAnchors ([ordered]@{
            heel_width = $neck["heel_width_in"]
            upper_bout = $body["upper_bout_in"]
            waist = $body["waist_in"]
            lower_bout = $body["lower_bout_in"]
        }) `
        -YScale ([double]$body["length_in"] / [double]$bodyProfile["reference_dimensions"]["body_length_in"])
    $headstockPointSet = Resolve-ProfilePoints `
        -Profiles $ShapeProfiles["headstock_profiles"] `
        -ProfileKey $headstockProfileKey `
        -ProfileType "headstock" `
        -ActualAnchors ([ordered]@{
            nut_width = $nutWidthIn
            headstock_width = $neck["headstock_width_in"]
        }) `
        -YScale ([double]$neck["headstock_length_in"] / [double]$headstockProfile["reference_dimensions"]["headstock_length_in"])

    if ($bodyProfileKey -ne $preset["body_profile"]) {
        $notes += "Body outline profile '$bodyProfileKey' is being applied on top of the '$presetKey' dimension set."
    }
    if ($headstockProfileKey -ne $preset["headstock_profile"]) {
        $notes += "Headstock profile '$headstockProfileKey' is being applied on top of the '$presetKey' dimension set."
    }

    $fusionParameters = [ordered]@{
        scaleLength = Round-Dim $scaleLengthIn
        nutWidth = Round-Dim $nutWidthIn
        bridgeStringSpacing = Round-Dim $bridgeStringSpacingIn
        stringCount = $stringCountValue
        fretCount = $fretCountValue
        neckJointFret = $neckJointFretValue
        neckJointFromNut = $neckJointFromNut
        bodyLength = $body["length_in"]
        lowerBout = $body["lower_bout_in"]
        upperBout = $body["upper_bout_in"]
        waistWidth = $body["waist_in"]
        bodyThickness = $body["thickness_in"]
        upperHornReach = $body["upper_horn_reach_in"]
        lowerHornReach = $body["lower_horn_reach_in"]
        heelWidth = $neck["heel_width_in"]
        headstockLength = $neck["headstock_length_in"]
        headstockWidth = $neck["headstock_width_in"]
    }

    foreach ($pointName in $bodyPointSet["points"].Keys) {
        $point = $bodyPointSet["points"][$pointName]
        $pointStem = "body$(Convert-ToPascalToken $pointName)"
        $fusionParameters["$pointStem" + "X"] = $point["x_in"]
        $fusionParameters["$pointStem" + "Y"] = $point["y_in"]
    }

    foreach ($pointName in $headstockPointSet["points"].Keys) {
        $point = $headstockPointSet["points"][$pointName]
        $pointStem = "headstock$(Convert-ToPascalToken $pointName)"
        $fusionParameters["$pointStem" + "X"] = $point["x_in"]
        $fusionParameters["$pointStem" + "Y"] = $point["y_in"]
    }

    foreach ($key in $fretPositions.Keys) {
        $parts = $key -split "_"
        $fusionKey = ("fret{0}" -f $parts[1])
        $fusionParameters[$fusionKey] = $fretPositions[$key]
    }

    return [ordered]@{
        name = $(if ($resolved.Contains("name")) { $resolved["name"] } else { $preset["name"] })
        preset = $presetKey
        instrument_class = $resolved["instrument_class"]
        body_profile = $bodyProfileKey
        headstock_profile = $headstockProfileKey
        inputs = [ordered]@{
            strings = $stringCountValue
            scale_length_in = Round-Dim $scaleLengthIn
            nut_width_in = Round-Dim $nutWidthIn
            bridge_string_spacing_in = Round-Dim $bridgeStringSpacingIn
            fret_count = $fretCountValue
            neck_joint_fret = $neckJointFretValue
        }
        scale_ratios = [ordered]@{
            raw_scale_ratio = Round-Dim $rawScaleRatio
            damped_scale_ratio = Round-Dim $dampedRatio
        }
        body_dimensions_in = $body
        neck_dimensions_in = $neck
        reference_positions_in = [ordered]@{
            bridge_from_nut_in = Round-Dim $scaleLengthIn
            twelfth_fret_from_nut_in = $twelfthFret
            neck_joint_from_nut_in = $neckJointFromNut
        }
        fret_positions_in = $fretPositions
        body_profile_points_in = $bodyPointSet["points"]
        headstock_profile_points_in = $headstockPointSet["points"]
        fusion_parameters = $fusionParameters
        notes = $notes
    }
}

function Format-Fusion {
    param([System.Collections.IDictionary]$Resolved)

    $invariantCulture = [System.Globalization.CultureInfo]::InvariantCulture
    $lines = @()
    $lines += "# $($Resolved["name"])"
    $lines += "# preset: $($Resolved["preset"])"
    foreach ($note in $Resolved["notes"]) {
        $lines += "# note: $note"
    }
    $lines += ""

    foreach ($key in $Resolved["fusion_parameters"].Keys) {
        $value = $Resolved["fusion_parameters"][$key]
        if ($value -is [int]) {
            $lines += "$key = $($value.ToString($invariantCulture))"
        }
        else {
            $formattedValue = ([double]$value).ToString("F4", $invariantCulture)
            $lines += "$key = $formattedValue in"
        }
    }

    return ($lines -join [Environment]::NewLine)
}

function Convert-ToCsvCell {
    param([string]$Value)

    if ($null -eq $Value) {
        return ""
    }

    $escaped = $Value.Replace('"', '""')
    if ($escaped.Contains(",") -or $escaped.Contains('"') -or $escaped.Contains("`n") -or $escaped.Contains("`r")) {
        return '"' + $escaped + '"'
    }

    return $escaped
}

function Format-Csv {
    param([System.Collections.IDictionary]$Resolved)

    $invariantCulture = [System.Globalization.CultureInfo]::InvariantCulture
    $unitlessKeys = @("stringCount", "fretCount", "neckJointFret")
    $lines = @("Name,Unit,Expression,Value,Comments,Favorite")

    foreach ($key in $Resolved["fusion_parameters"].Keys) {
        $value = $Resolved["fusion_parameters"][$key]
        $isUnitless = $unitlessKeys -contains $key
        $unit = if ($isUnitless) { "" } else { "in" }
        $expression = if ($isUnitless) {
            ([int]$value).ToString($invariantCulture)
        }
        else {
            ([double]$value).ToString("F4", $invariantCulture)
        }
        $displayValue = if ($isUnitless) { $expression } else { "$expression in" }
        $comment = "Generated from $($Resolved["name"])"

        $cells = @(
            $key,
            $unit,
            $expression,
            $displayValue,
            $comment,
            "FALSE"
        )
        $lines += (($cells | ForEach-Object { Convert-ToCsvCell $_ }) -join ",")
    }

    return ($lines -join [Environment]::NewLine)
}

try {
    $presetPath = Join-Path $PSScriptRoot "presets\instruments.json"
    $shapeProfilePath = Join-Path $PSScriptRoot "presets\shape_profiles.json"
    $presetData = Get-JsonData -Path $presetPath
    $shapeProfiles = Get-JsonData -Path $shapeProfilePath

    $specRequest = [ordered]@{}
    if ($Spec) {
        $specPath = if ([System.IO.Path]::IsPathRooted($Spec)) { $Spec } else { Join-Path $PSScriptRoot $Spec }
        $specRequest = Get-JsonData -Path $specPath
    }

    $cliRequest = [ordered]@{}
    if ($PSBoundParameters.ContainsKey("Preset") -or -not $Spec) {
        $cliRequest["preset"] = $Preset
    }
    if ($PSBoundParameters.ContainsKey("ScaleLength")) {
        $cliRequest["scale_length_in"] = $ScaleLength
    }
    if ($PSBoundParameters.ContainsKey("BodyProfile")) {
        $cliRequest["body_profile"] = $BodyProfile
    }
    if ($PSBoundParameters.ContainsKey("HeadstockProfile")) {
        $cliRequest["headstock_profile"] = $HeadstockProfile
    }
    if ($PSBoundParameters.ContainsKey("NutWidth")) {
        $cliRequest["nut_width_in"] = $NutWidth
    }
    if ($PSBoundParameters.ContainsKey("BridgeSpacing")) {
        $cliRequest["bridge_string_spacing_in"] = $BridgeSpacing
    }
    if ($PSBoundParameters.ContainsKey("Strings")) {
        $cliRequest["strings"] = $Strings
    }
    if ($PSBoundParameters.ContainsKey("FretCount")) {
        $cliRequest["fret_count"] = $FretCount
    }
    if ($PSBoundParameters.ContainsKey("NeckJointFret")) {
        $cliRequest["neck_joint_fret"] = $NeckJointFret
    }

    $specRequest = Merge-Hashtable $specRequest $cliRequest
    $resolved = Resolve-Instrument -SpecRequest $specRequest -PresetData $presetData -ShapeProfiles $shapeProfiles

    if ($Format -eq "fusion") {
        Write-Output (Format-Fusion -Resolved $resolved)
    }
    elseif ($Format -eq "csv") {
        Write-Output (Format-Csv -Resolved $resolved)
    }
    else {
        $resolved | ConvertTo-Json -Depth 8
    }
}
catch {
    [Console]::Error.WriteLine(("Fretwire validation error: {0}" -f $_.Exception.Message))
    exit 2
}
