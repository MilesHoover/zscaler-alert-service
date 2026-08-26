### 2026 Update

This project was originally built in 2023 and this is a brand new repository hence the few commits. 

# Zscaler_Alerts

Python script solution that will alert/notify of potential Zscaler issues in stores using the events stream from the VMware VeloCloud SD-WAN solution

## Basic Program Flow

Runs every 3 minutes:

0. Check if there are any unresolved events in the DB, if so, store them in a list.

1. Authenticate to Velocloud Orchestrator API

2. Grab all CSS events from the last 12 Hours (default time period)

3. If there were any unresolved events in the DB, compare new events to the stored list and remove any that are resolved. If there are still unresolved events in the DB, send an alert.

4. Check the new list of events for any that are currently unresolved, if so, store the in the database and send an alert
