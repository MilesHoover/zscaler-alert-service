from datetime import datetime
from dotenv import load_dotenv
import json
import os
import psycopg2
import requests
from slack_sdk.webhook import WebhookClient
import smtplib


# stores the number in seconds to wait before sending an alert
ALERT_THRESHOLD = 240

# stores the number of times before re-alerting a down event
# 1 = 4 minutes (7 or 28 minutes as default)
# disable re-alerting by setting to .1
RE_ALERT_THRESHOLD = .1

# Ignore list for stores that do not need to be alerted
# Insert edgeName as a string
# Example: ["edge123", "edge456"]
IGNORE_LIST = []

class ZscalerAlert():
    def __init__(self):
        # Load the .env file
        load_dotenv()

        # Create a session
        self.session = requests.Session()

        # Create a DB connection
        self.db_connection = psycopg2.connect(
            host=os.getenv('DB_HOST'),
            database=os.getenv('DB_NAME'),
            user=os.getenv('DB_USER'),
            password=os.getenv('DB_PASSWORD')
        )

        # Create a cursor
        self.db_cursor = self.db_connection.cursor()

        # URL information
        self.FQDN = os.getenv('VCO_FQDN')
        self.API_BASE = "/portal/rest/"

        # header information
        self.headers = { "Content-Type": "application/json" }

    def get_stored_events(self):
        """
        Checks the DB for unresolved CSS_DOWN events
        """
        # check for unresolved events
        self.db_cursor.execute("SELECT * FROM css_events")

        # Get the results
        # Example: [{'event': 'ALL_CSS_DOWN', 'edgeName': 'edge123', 'timestamp': '2021-07-25T12:05:15.000Z'}, {...}]
        stored_events = self.db_cursor.fetchall()

        if (len(stored_events) >= 0):
            print("Stored events found:")
            print("--------------------")

            # Convert list of tuples to list of dictionaries
            stored_list = []

            for row in stored_events:
                stored_list.append(row[0])

            print(f"{stored_list}\n")

            self.authenticate_user()
            self.get_new_events(stored_list)
        else:
            print("No stored events found...\n")

            self.authenticate_user()
            self.get_new_events([])

    def authenticate_user(self):
        """
        Authenticates to the VCO with enterprise user credentials
        Stores a cookie in the session object
        """
        # Build the endpoint URL
        auth_method = "login/enterpriseLogin"
        login_endpoint = f"https://{self.FQDN}{self.API_BASE}{auth_method}"

        # Credentials
        data = { "username": os.getenv('VCO_USERNAME'), "password": os.getenv('VCO_PASSWORD') }

        # Authenticate
        auth = self.session.post(login_endpoint, headers=self.headers, data=json.dumps(data), allow_redirects=True, verify=True)

        print("Attempting to authenticate:")
        print("---------------------------------------")

        # Check the response
        try: 
            auth.raise_for_status()
            print("Authentication Successful\n")
        except requests.exceptions.HTTPError as error:
            print(error)
            print("Authentication Failed\n")
    
    def get_new_events(self, stored_list):
        """
        Call the getEnterpriseEvents API method to get all CSS events
        """
        # Build the endpoint URL
        event_method = "event/getEnterpriseEvents"
        events_endpoint = f"https://{self.FQDN}{self.API_BASE}{event_method}"

        # Build the payload to filter for CSS errors in the last 12 hours (default time)
        payload = {
            "filter": {
                "rules": [
                    {
                        "field": "event",
                        "op": "contains",
                        "values": [
                            "CSS"
                        ]
                    }
                ]
            }
        }

        # Call the API
        response = self.session.post(events_endpoint, headers=self.headers, data=json.dumps(payload), verify=True)

        if (response.status_code == 200):
            # Deserialize the JSON response
            response_dict = response.json()

            # Create a list of dictionaries from the response
            # Time format: "2023-07-25T12:05:15.000Z"
            response_list = []

            for event in response_dict['data']:
                event_dict = {
                    "edgeName": event['edgeName'],
                    "event": event['event'],
                    "timestamp": event['eventTime']
                }

                response_list.append(event_dict)

            # Compare new events and stored events
            if (len(stored_list) > 0):
                print("Comparing stored events and new events:")
                print("---------------------------------------")

                self.compare_events(response_list, stored_list)

                print("Finding new unresolved CSS_DOWN events:")
                print("---------------------------------------")

                self.find_down_events(response_list)
            else:
                # Parse the response for down events
                print("Finding new unresolved CSS_DOWN events:")
                print("---------------------------------------")
                self.find_down_events(response_list)
        else:
            print(response.text)

            return print("Call Failed\n")
        
    def compare_events(self, response_list, stored_list):
        """
        Compares the new events to the stored events
        response_list is newest events to oldest
        """
        # Get list sizes
        response_response_list_size = len(response_list)
        stored_response_list_size = len(stored_list)

        # iterate through the stored list
        for i in range(stored_response_list_size):
            # iterate through the response list
            for n in range(response_response_list_size):
                if (response_list[n]['edgeName'] == stored_list[i]['edgeName'] and response_list[n]['event'] == "ALL_CSS_DOWN"):
                    # Event is still down or has come up and gone back down within the span of 1 minute

                    print(f"Stored event: {stored_list[i]['edgeName']} is still unresolved\n")

                    # Check if an alert has already been sent by the edgeName
                    self.db_cursor.execute("SELECT alert_sent FROM css_events WHERE data->>'edgeName' = %s", [stored_list[i]['edgeName']])
                    alert_sent = self.db_cursor.fetchone()[0]

                    # Check to see if an alert should be sent
                    # An alert should only be sent if the event has been unresolved for 4 minutes or more (default)
                    # Only alerts the first time an event has been down for 4 minutes or every 28 minutes after that
                    if (self.check_time(stored_list[i]['timestamp']) >= ALERT_THRESHOLD and alert_sent == False):
                        # Send alerts

                        # self.send_email_alert(stored_list[i], "down")
                        self.send_slack_alert(stored_list[i])

                        # set alert_sent to True
                        self.db_cursor.execute("UPDATE css_events SET alert_sent = %s WHERE data = %s", [True, json.dumps(stored_list[i])])
                        self.db_connection.commit()

                    # Update the times_down count
                    self.update_down_count(json.dumps(stored_list[i]))

                    break
                elif (response_list[n]['edgeName'] == stored_list[i]['edgeName'] and response_list[n]['event'] == "CSS_UP"):
                    # Event resolved
                    print(f"Stored event: {stored_list[i]['edgeName']} has been resolved - deleting\n")

                    # Check if an alert has already been sent by the edgeName
                    self.db_cursor.execute("SELECT alert_sent FROM css_events WHERE data->>'edgeName' = %s", [stored_list[i]['edgeName']])
                    alert_sent = self.db_cursor.fetchone()[0]
                    
                    # Check to see if an up alert should be sent
                    # An alert should only be sent if the event has been unresolved for 4 minutes or more (default)
                    if (self.check_time(stored_list[i]['timestamp']) >= ALERT_THRESHOLD and alert_sent == True):
                        # Alert that event has recovered

                        # self.send_email_alert(response_list[n], "up")
                        self.send_slack_alert(response_list[n])

                    # Serialize the stored event
                    up_event = json.dumps(stored_list[i])

                    # Delete the stored event
                    self.delete_stored_event(up_event)

                    break
                elif (n == response_response_list_size - 1):
                    # Stored event still not resolved - would need to be down for 12+ hours (not found in the response list)
                    
                    print(f"Stored event: {stored_list[i]['edgeName']} has been unresolved for over 12 hours\n")

                    # Check if an alert has already been sent by the edgeName
                    self.db_cursor.execute("SELECT alert_sent FROM css_events WHERE data->>'edgeName' = %s", [stored_list[i]['edgeName']])
                    alert_sent = self.db_cursor.fetchone()[0]

                    # send alert
                    if (self.check_time(stored_list[i]['timestamp']) >= ALERT_THRESHOLD and alert_sent == False):
                        # Send alerts

                        # Update the times_down count
                        self.update_down_count(json.dumps(stored_list[i]))

                        # self.send_email_alert(stored_list[i], "down")
                        self.send_slack_alert(stored_list[i])

                        # set alert_sent to True
                        self.db_cursor.execute("UPDATE css_events SET alert_sent = %s WHERE data = %s", [True, json.dumps(stored_list[i])])
                        self.db_connection.commit()
                    
                    # Update the times_down count
                    self.update_down_count(json.dumps(stored_list[i]))

    def update_down_count(self, stored_event):
        """
        Updates the times_down count in the DB
        example fetchone: [(0,)]
        """
        # Get the current count
        self.db_cursor.execute("SELECT times_down FROM css_events WHERE data = %s", [stored_event])
        current_count = self.db_cursor.fetchone()[0]

        # Update the count
        self.db_cursor.execute("UPDATE css_events SET times_down = %s WHERE data = %s", [current_count + 1, stored_event])

        # Commit the data
        self.db_connection.commit()

        # get the updated count and return it
        self.db_cursor.execute("SELECT times_down FROM css_events WHERE data = %s", [stored_event])
        times_down = self.db_cursor.fetchone()[0]

        return times_down

    def check_time(self, stored_timestamp):
        """
        Checks the time of the stored event to see if an alert should be sent
        Time format input: "2023-07-25T13:26:48.000Z" - ISO 8601

        finds the difference between the stored time and the current time
        """
        # Get the current time without microseconds in ISO 8601 format as a datetime object
        current_time = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

        # Convert the current time to a datetime object
        current_time = datetime.strptime(current_time, "%Y-%m-%dT%H:%M:%SZ")

        # Convert the stored time to a datetime object
        stored_time = datetime.strptime(stored_timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")

        # Find the difference between the current time and the stored time
        time_difference = current_time - stored_time

        # Convert the time difference to seconds without decimals
        time_difference = time_difference.total_seconds()

        print(f"Time stored: {time_difference} seconds\n")

        # Return the time difference in seconds
        return time_difference

    def delete_stored_event(self, stored_event):
        """
        Deletes the stored event from the DB
        """

        # Delete the stored event
        self.db_cursor.execute("DELETE FROM css_events WHERE data = %s", [stored_event])

        # check if the event was deleted
        self.db_cursor.execute("SELECT * FROM css_events")
        print(self.db_cursor.fetchall())

        # Commit the data
        self.db_connection.commit()
        
    def find_down_events(self, response_list):
        """
        Finds ALL_CSS_DOWN events that have not been resolved yet
        finds down events oldest to newest (default order)
        checks if event comes up newest to oldest
        """
        # Reverse the list so that the oldest events are first
        reversed_response_list = response_list.copy()
        reversed_response_list.reverse()

        # Get the size of the list
        response_list_size = len(response_list)

        # Loop through the reversed_response_list (oldest to newest) dictionaries and find CSS_DOWN events
        for i in range(response_list_size):
            # Check DB for unresolved events
            if (reversed_response_list[i]['event'] == "ALL_CSS_DOWN" and reversed_response_list[i]['edgeName'] not in IGNORE_LIST):
                print(f"Down event found: {reversed_response_list[i]['edgeName']} - {reversed_response_list[i]['event']} - {reversed_response_list[i]['timestamp']} UTC")

                # check if last item in list
                if (i == response_list_size - 1):
                    k = i
                else:
                    k = i + 1

                # Loop through the response list to find if the down event is resolved (newest to oldest)
                for n in range(response_list_size - i):
                    if (response_list[n]['edgeName'] == reversed_response_list[i]['edgeName'] and response_list[n]['event'] == "CSS_UP"):
                        # Event resolved
                        print(f"Event resolved: {response_list[n]['edgeName']} - {response_list[n]['event']} - {response_list[n]['timestamp']} UTC\n")
                        break
                    elif (n == response_list_size - (i + 1)):
                        # End of list reached and event not resolved

                        # Serialize the down_event dictionary
                        down_event = json.dumps(reversed_response_list[i])

                        # check if the event is already stored based on the edgeName
                        self.db_cursor.execute("SELECT * FROM css_events WHERE data->>'edgeName' = %s", [reversed_response_list[i]['edgeName']])
                        stored_event = self.db_cursor.fetchone()

                        if (stored_event == None):
                            # Store the event
                            print(f"Unresolved: {reversed_response_list[i]['edgeName']} - {reversed_response_list[i]['event']} - {reversed_response_list[i]['timestamp']} UTC")
                            try:
                                self.store_down_event(down_event)
                                print("Event stored\n")
                            except Exception as error:
                                print(error)
                        else:
                            print(f"{reversed_response_list[i]['edgeName']} is already stored\n")

                        break

    def store_down_event(self, down_event):
        """
        stores the css events data in a PostgreSQL database as a JSONB object
        """
        # Insert the data and update down count
        self.db_cursor.execute("INSERT INTO css_events (data) VALUES (%s)", [down_event])
        self.db_connection.commit()

    # Email integration has been put on hold for the time being

    def send_email_alert(self, event_data, event_type):
        sender = os.getenv('SMTP_SENDER')
        receivers = os.getenv('SMTP_RECEIVERS')

        # Build the messages
        down_message = f"""
        From: {sender}
        To: {receivers}
        Subject: CSS_DOWN Event\n

        The following store network connection to Zscaler is DOWN:\n
        {event_data}
        """

        up_message = f"""
        From: {sender}
        To: {receivers}
        Subject: ALL_CSS_UP Event\n

        The following store network connection to Zscaler is back UP:\n
        {event_data}
        """

        if (event_type == "down"):
            try:
                smtpObj = smtplib.SMTP(os.getenv('EMAIL'))
                smtpObj.sendmail(sender, receivers, down_message)
                print("Successfully sent email\n")
            except SMTPException:
                print("Error: unable to send email")
        elif (event_type == "up"):
            try:
                smtpObj = smtplib.SMTP(os.getenv('EMAIL'))
                smtpObj.sendmail(sender, receivers, up_message)
                print("Successfully sent email\n")
            except SMTPException:
                print("Error: unable to send email")

    def send_slack_alert(self, event_data):
        url = os.getenv('SLACK_WEBHOOK_URL')
        webhook = WebhookClient(url)

        # Split the event string to get the event type
        event_type = event_data.get('event').split('_')[-1]

        # build & send message for down/up event
        try:
            response = webhook.send(
                text=f"""
                The following store network connection to Zscaler is {event_type}:\n
                {event_data.get('edgeName')}
                {event_data.get('event')}
                {event_data.get('timestamp')}
                """,
            )
            assert response.status_code == 200
            assert response.body == "ok"
        except Exception as error:
            print(error)

# Instantiate the class
zscaler_alert = ZscalerAlert()

# This function triggers the rest of the script as needed
zscaler_alert.get_stored_events()

# Close the DB connection + Cursor
zscaler_alert.db_connection.close()
zscaler_alert.db_cursor.close()