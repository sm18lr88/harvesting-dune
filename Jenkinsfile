// harvesting-dune: tests, lint, the Windows installer and the release ZIP, and their install tests.
// Runs on the Windows agent that ci/jenkins/setup.ps1 registers on this PC.
// With RELEASE_TAG it builds that GitHub release and attaches the installer, the ZIP and latest.json to it.
pipeline {
    agent { label 'windows' }
    parameters {
        string(name: 'RELEASE_TAG', defaultValue: '', description: 'A published release, such as v0.1.0. Leave empty to build master.')
    }
    options {
        timeout(time: 60, unit: 'MINUTES')
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '30', artifactNumToKeepStr: '5'))
        skipDefaultCheckout()
    }
    stages {
        stage('Checkout') {
            steps {
                script {
                    if (params.RELEASE_TAG) {
                        // poll: false, so a release build never changes what master polling compares against
                        checkout(changelog: false, poll: false, scm: [$class: 'GitSCM',
                            branches: [[name: "refs/tags/${params.RELEASE_TAG}"]],
                            userRemoteConfigs: [[url: 'https://github.com/sm18lr88/harvesting-dune.git', credentialsId: 'github',
                                                 refspec: "+refs/tags/${params.RELEASE_TAG}:refs/tags/${params.RELEASE_TAG}"]]])
                    } else {
                        checkout scm
                    }
                }
            }
        }
        stage('Version') {
            steps {
                script {
                    // a release tag that differs from the pyproject version stops the build here
                    env.VERSION = pwsh(returnStdout: true, script: 'ci\\release-version.ps1 -Tag $env:RELEASE_TAG').trim()
                    echo "Version: ${env.VERSION}"
                }
            }
        }
        stage('Tests') {
            steps {
                pwsh 'uv sync --locked; if ($LASTEXITCODE) { exit $LASTEXITCODE }; uv run pytest -q; exit $LASTEXITCODE'
            }
        }
        stage('Lint') {
            steps {
                pwsh 'uvx ruff check src tests server --select F,E9,B; exit $LASTEXITCODE'
                powershell 'ci\\check-scripts.ps1; exit $LASTEXITCODE'  // Windows PowerShell 5.1, as the autorun task uses
            }
        }
        stage('Installer') {
            steps {
                pwsh 'ci\\build-installer.ps1 -Version $env:VERSION'
                pwsh 'ci\\test-installer.ps1 -LocalGuildPython "$PWD\\.venv\\Scripts\\python.exe"'
            }
        }
        stage('ZIP') {
            steps {
                // Windows PowerShell 5.1, as on a guildmate's PC. build-zip.ps1 also writes dist\latest.json.
                powershell 'installer\\build-zip.ps1 -Version $env:VERSION'
                // uv comes from the internet into the test folder, as on a PC without uv; this PC's uv stays untouched.
                // The folder is not under TEMP: install.ps1 refuses a temporary install folder.
                powershell '''
                    $work = Join-Path $PWD "dist\\zip test"
                    installer\\test-zip.ps1 -Zip "dist\\harvesting-dune-$env:VERSION.zip" -WorkDir $work `
                        -LocalGuildPython "$PWD\\.venv\\Scripts\\python.exe" -UvSources 'astral,github' -UvDir "$work\\uv"
                    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
                '''
                archiveArtifacts artifacts: "dist/*.exe, dist/harvesting-dune-${env.VERSION}.zip, dist/latest.json", fingerprint: true
            }
        }
        stage('Attach to the release') {
            when { expression { params.RELEASE_TAG } }
            steps {
                withCredentials([usernamePassword(credentialsId: 'github', usernameVariable: 'GH_USER', passwordVariable: 'GH_TOKEN')]) {
                    // latest.json last: installed copies (scripts\update.ps1) read it, then download the zip it names
                    pwsh '''
                        $repo = 'sm18lr88/harvesting-dune'
                        foreach ($asset in (Get-Item dist\\*.exe).FullName, (Get-Item "dist\\harvesting-dune-$env:VERSION.zip").FullName, (Get-Item dist\\latest.json).FullName) {
                            gh release upload $env:RELEASE_TAG $asset --clobber -R $repo
                            if ($LASTEXITCODE) { throw "uploading $asset failed ($LASTEXITCODE)" }
                        }
                    '''
                }
            }
        }
    }
}
