workspace "Change review" "Example deployment of a review CLI in a build service" {
    model {
        developer = person "Developer" "Submits a change and decides when to merge."
        operator = person "Operator" "Investigates failed checks."
        forge = softwareSystem "Code hosting" "Owns repositories and branch protection." "External"
        checks = softwareSystem "Change checks" "Reports findings for one revision." {
            worker = container "Check worker" "Runs the selected review." "Python" {
                driver = component "Review driver" "Chooses a baseline and compares findings." "Python"
                imports = component "Import analysis" "Resolves Python dependencies and boundary violations." "Python AST"
                symbols = component "Symbol analysis" "Resolves incoming and outgoing calls." "basedpyright"
            }
            store = container "Build artifacts" "Retains reports keyed by revision." "Object storage" "Database"
        }

        developer -> forge "Submits a change"
        operator -> checks "Investigates failures"
        forge -> checks "Requests a check"
        checks -> forge "Reports a result"
        forge -> worker "Dispatches a job" "HTTPS"
        operator -> worker "Replays a failed check" "CLI"
        worker -> store "Saves the report" "HTTPS"
        worker -> forge "Posts the result" "HTTPS"
        driver -> imports "Checks a dependency boundary" "Python call"
        driver -> symbols "Requests selected definitions" "Python call"

        staging = deploymentEnvironment "Staging" {
            deploymentNode "Build network" "Isolates staging jobs" "Private network" {
                deploymentNode "Runner" "Executes one job" "Linux VM" {
                    containerInstance worker
                }
                deploymentNode "Storage service" "Retains staging results" "Managed storage" {
                    containerInstance store
                }
            }
        }
    }
    views {
        systemLandscape landscape "Engineering tools and their users" {
            include *
            autoLayout lr
        }
        systemContext checks context "Who requests a check and who receives its result?" {
            include *
            autoLayout lr
        }
        container checks runtime "Who writes the report?" {
            include *
            autoLayout lr
        }
        component worker ownership "Which analysis owns a dependency decision?" {
            include *
            autoLayout lr
        }
        dynamic checks publish "Publish a completed check" {
            forge -> worker "Dispatch the requested revision"
            worker -> store "Persist the completed report"
            worker -> forge "Publish the status and report link"
            autoLayout lr
        }
        deployment checks staging topology "Where can a staging check fail?" {
            include *
            autoLayout lr
        }
        styles {
            element "Person" {
                shape Person
            }
            element "Database" {
                shape Cylinder
            }
            element "External" {
                background #54616c
                color #ffffff
            }
        }
    }
}
