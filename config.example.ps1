# Use a private copy outside the source and fill in the environment values before network deployment.
$env:MURKOSHA_HTTPS = '1'
$env:MURKOSHA_SITE_URL = 'https://shelter.example.test'
$env:MURKOSHA_ALLOW_INDEXING = '0'
# Provide MURKOSHA_SECRET from the private environment of the service account.

