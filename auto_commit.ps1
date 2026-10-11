$logFile = "D:\workspace\auto_commit.log"
$date = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

# Function to log messages
function Log-Message {
    param([string]$Message)
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $logFile -Value "[$timestamp] $Message"
}

Log-Message "Starting auto-commit task..."

try {
    Set-Location -Path "D:\workspace"
    
    # Check for git status
    $status = git status --porcelain
    
    if ($status) {
        Log-Message "Changes detected. Committing..."
        
        # Add all changes
        git add . 2>&1 | Out-String | ForEach-Object { Log-Message "Git Add: $_" }
        
        # Commit
        $commitMsg = "Auto-commit: $date"
        git commit -m "$commitMsg" 2>&1 | Out-String | ForEach-Object { Log-Message "Git Commit: $_" }
        
        # Push to origin
        Log-Message "Pushing to origin..."
        git push origin main 2>&1 | Out-String | ForEach-Object { Log-Message "Git Push Origin: $_" }
        
        # Push to remote_rl
        Log-Message "Pushing to remote_rl..."
        git push remote_rl main 2>&1 | Out-String | ForEach-Object { Log-Message "Git Push Remote_rl: $_" }
        
        # Push to GitHub
        $githubRemote = "github"
        Log-Message "Checking for GitHub remote: $githubRemote..."
        
        # Get the remote URL to verify it exists
        $githubUrl = git remote get-url $githubRemote 2>&1
        
        if ($_) {
            Log-Message "GitHub remote not found. Attempting to add..."
            $currentRemote = git config --get remote.origin.url
            Log-Message "Current origin: $currentRemote"
            
            # Add GitHub remote
            git remote add github https://github.com/caiyuhen/j_workspace.git 2>&1 | Out-String | ForEach-Object { Log-Message "Git Remote Add: $_" }
        }
        
        # Push to GitHub
        Log-Message "Pushing to GitHub (github remote)..."
        git push github main --set-upstream 2>&1 | Out-String | ForEach-Object { Log-Message "Git Push GitHub: $_" }
        
        Log-Message "Auto-commit completed successfully."
    } else {
        Log-Message "No changes detected. Skipping commit."
    }
} catch {
    Log-Message "Error occurred: $($_.Exception.Message)"
}