Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$form = New-Object Windows.Forms.Form
$form.Text = 'ClearTrace | Brave Search'
$form.ClientSize = New-Object Drawing.Size(690, 395)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.StartPosition = 'CenterScreen'
$form.Font = New-Object Drawing.Font('Segoe UI', 10)

function Add-Control($Type, $Text, $X, $Y, $Width, $Height) {
    $control = New-Object "Windows.Forms.$Type"
    $control.Text = $Text
    $control.SetBounds($X, $Y, $Width, $Height)
    $form.Controls.Add($control)
    $control
}

$null = Add-Control Label 'Brave Search API key (kept until you close this window)' 16 12 650 24
$key = Add-Control TextBox '' 16 38 658 28
$key.UseSystemPasswordChar = $true
$null = Add-Control Label 'Search terms (sent to Brave)' 16 76 650 24
$query = Add-Control TextBox 'Greenville SC' 16 102 535 28
$query.MaxLength = 600
$search = Add-Control Button 'Search' 560 99 114 32
$form.AcceptButton = $search
$status = Add-Control Label 'Paste your key and click Search to try the sample.' 16 141 658 24
$results = Add-Control ListBox '' 16 172 658 170
$results.DisplayMember = 'Title'
$results.HorizontalScrollbar = $true
$open = Add-Control Button 'Open selected result' 16 350 180 30
$open.Enabled = $false

function Search-Brave([string]$Token, [string]$Terms) {
    $escaped = [uri]::EscapeDataString($Terms)
    $endpoint = "https://api.search.brave.com/res/v1/web/search?q=$escaped&count=10"
    $headers = @{ 'X-Subscription-Token' = $Token; Accept = 'application/json' }
    Invoke-RestMethod -Uri $endpoint -Headers $headers -TimeoutSec 10 -MaximumRedirection 0 -ErrorAction Stop
}

$search.Add_Click({
    $results.Items.Clear()
    if (!$key.Text.Trim() -or !$query.Text.Trim()) {
        $status.Text = 'Enter your Brave Search API key and a search term.'
        return
    }
    $status.Text = 'Searching Brave...'
    $status.Refresh()
    $form.UseWaitCursor = $true
    try {
        $response = Search-Brave $key.Text.Trim() $query.Text.Trim()
        foreach ($item in $response.web.results) {
            $uri = $null
            if ([uri]::TryCreate($item.url, [UriKind]::Absolute, [ref]$uri) -and
                $uri.Scheme -in 'http', 'https') {
                [void]$results.Items.Add([pscustomobject]@{ Title = [string]$item.title; Url = $uri.AbsoluteUri })
            }
        }
        $status.Text = "Brave returned $($results.Items.Count) results."
        if ($results.Items.Count) { $results.SelectedIndex = 0 }
    }
    catch {
        $code = 0
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        $status.Text = switch ($code) {
            { $_ -in 401, 403 } { 'Brave rejected the key. Check that it is a Search API key.' }
            429 { 'Brave reported a rate or usage limit. Check your Brave dashboard.' }
            0 { 'Could not reach Brave. Check your internet connection and try again.' }
            default { "Brave returned HTTP $code." }
        }
    }
    finally { $form.UseWaitCursor = $false }
})

$results.Add_SelectedIndexChanged({ $open.Enabled = $results.SelectedIndex -ge 0 })
$open.Add_Click({
    if ($results.SelectedItem) {
        try { Start-Process -FilePath $results.SelectedItem.Url -ErrorAction Stop }
        catch { $status.Text = 'Windows could not open the selected result.' }
    }
})
try { [void]$form.ShowDialog() }
finally { $key.Clear(); $form.Dispose() }
