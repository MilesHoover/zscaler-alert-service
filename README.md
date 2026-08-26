# Zscaler_Alerts

Python script solution that will alert/notify of potential Zscaler issues in stores using the events stream from the VMware VeloCloud SD-WAN solution

## Basic Program Flow

Runs every 3 minutes:

0. Check if there are any unresolved events in the DB, if so, store them in a list.

1. Authenticate to Velocloud Orchestrator API

2. Grab all CSS events from the last 12 Hours (default time period)

3. If there were any unresolved events in the DB, compare new events to the stored list and remove any that are resolved. If there are still unresolved events in the DB, send an alert.

4. Check the new list of events for any that are currently unresolved, if so, store the in the database and send an alert

## TODO

### Sprint 1 - July 3rd - 9th

- [x] Finish basic program functionality
- [x] Successfully store artificial down event in DB and send alert to myself

### Sprint 2 - July 10th - 16th

- [x] Complete email alert functionality
- [x] refactoring and cleanup

### Sprint 3 - July 17th - August 2nd

- [x] Implement flock to prevent multiple instances of program from running
- [x] Implement slack integration
- [] Rigourously test program
- [] Create presentation for program
- [] Write simple unit tests for program (stretch goal)
- [] Write simple CI/CD pipeline to automate testing and deployment (stretch goal)
- [] Install & setup Docker on server for environment configuration (stretch goal)
- [] make simple frontend (stretch goal)
