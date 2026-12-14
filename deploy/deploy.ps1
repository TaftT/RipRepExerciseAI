# Deploys the workout server to Cloud Run. Run from the repo root in PowerShell: .\deploy\deploy.ps1
# Reads the secrets from your local .env and never prints a value. Safe to run again: it updates what exists.
$ErrorActionPreference = "Stop"
$Project = "riprepfit"; $Region = "us-central1"; $Service = "exerciseai-server"
$Account = "exerciseai-server"; $AccountEmail = "$Account@$Project.iam.gserviceaccount.com"
$Secrets = "GEMINI_LLM_API_KEY", "MONGODB_URI", "MONGODB_USERNAME", "MONGODB_PASSWORD"
$Plain = "GEMINI_LLM_BASE_URL", "GEMINI_LLM_MODEL", "GEMINI_LLM_EMBEDDING_MODEL"
$Optional = "MONGODB_DB"  # config.py defaults it to "exerciseai"

function Run {  # run gcloud and stop the script if it fails
    & gcloud @args
    if ($LASTEXITCODE -ne 0) { throw "gcloud failed (exit code $LASTEXITCODE): gcloud $($args[0..2] -join ' ')" }
}

$values = @{}
Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$') { $values[$Matches[1]] = $Matches[2].Trim('"').Trim("'") }
}
foreach ($name in $Secrets + $Plain) { if (-not $values[$name]) { throw "$name is missing in .env" } }

Write-Host "1/4 enabling services"
Run services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project $Project

Write-Host "2/4 service account (Firestore access only)"
if (-not (& gcloud iam service-accounts list --project $Project --filter "email=$AccountEmail" --format "value(email)")) {
    Run iam service-accounts create $Account --display-name "exerciseAI server" --project $Project
}
Run projects add-iam-policy-binding $Project --member "serviceAccount:$AccountEmail" --role roles/datastore.user --condition None | Out-Null

Write-Host "3/4 secrets"
foreach ($name in $Secrets) {
    $file = New-TemporaryFile
    [IO.File]::WriteAllText($file.FullName, $values[$name])  # no trailing newline, no byte-order mark
    try {
        if (& gcloud secrets list --project $Project --filter "name~/$name$" --format "value(name)") {
            Run secrets versions add $name --data-file $file.FullName --project $Project | Out-Null
        } else {
            Run secrets create $name --data-file $file.FullName --replication-policy automatic --project $Project | Out-Null
        }
    } finally { Remove-Item $file.FullName -Force }
    Run secrets add-iam-policy-binding $name --member "serviceAccount:$AccountEmail" --role roles/secretmanager.secretAccessor --project $Project | Out-Null
}

Write-Host "4/4 build and deploy (a few minutes)"
$vars = @($Plain + @($Optional | Where-Object { $values[$_] }) | ForEach-Object { "$_=$($values[$_])" }) + "CORS_ORIGINS=https://riprepfit.web.app,https://riprepfit.firebaseapp.com" + "AI_DAILY_LIMIT=5"
$secretMap = ($Secrets | ForEach-Object { "$_=${_}:latest" }) -join ","
# "^#^" tells gcloud to split the variables on "#", because the CORS list contains commas
Run run deploy $Service --source . --project $Project --region $Region `
    --service-account $AccountEmail --allow-unauthenticated `
    --timeout 300 --max-instances 1 --concurrency 40 --no-cpu-throttling --cpu 1 --memory 1Gi `
    --set-env-vars ("^#^" + ($vars -join "#")) --set-secrets $secretMap
Write-Host "done. Check it with: curl (gcloud run services describe $Service --region $Region --project $Project --format 'value(status.url)')/api/health"
