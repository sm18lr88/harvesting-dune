// The two Jenkins jobs, read by casc.yaml. Their pipelines live in the repository.
def repo = 'https://github.com/sm18lr88/harvesting-dune.git'

pipelineJob('harvesting-dune') {
    description('Tests, lint, builds the Windows installer and the release ZIP and tests both. Runs for every new commit on master. ' +
                'With RELEASE_TAG it builds that GitHub release and attaches the installer, the ZIP and latest.json to it.')
    parameters {
        stringParam('RELEASE_TAG', '', 'A published release, such as v0.1.0. Leave empty to build master.')
    }
    properties {
        pipelineTriggers {
            triggers {
                pollSCM { scmpoll_spec('H/5 * * * *') }
            }
        }
    }
    definition {
        cpsScm {
            scm {
                git {
                    remote { url(repo); credentials('github') }
                    branch('*/master')
                }
            }
            scriptPath('Jenkinsfile')
            lightweight(true)
        }
    }
}

pipelineJob('harvesting-dune-releases') {
    description('Every 10 minutes: builds each published GitHub release that has no latest.json yet.')
    properties {
        pipelineTriggers {
            triggers {
                cron { spec('H/10 * * * *') }
            }
        }
    }
    definition {
        cpsScm {
            scm {
                git {
                    remote { url(repo); credentials('github') }
                    branch('*/master')
                }
            }
            scriptPath('ci/jenkins/Jenkinsfile.releases')
            lightweight(true)
        }
    }
}
