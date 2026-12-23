# Resolved Tickets: Login and App Issues

## Ticket: App closes when the customer signs in (resolved)
Symptom: The mobile app closes immediately after the customer enters their password.
Cause: The app was out of date. Version 4.2.0 had a bug with saved sessions that appeared on some Android phones.
Resolution: Ask the customer to update the app to version 4.2.1 or later from the app store, then sign in again. If the crash continues after updating, clear the app's data from the phone settings and sign in again.

## Ticket: Two-factor code is never received (resolved)
Symptom: The customer does not receive the verification code by text message.
Cause: The phone number on the account had a typing error in the country code.
Resolution: Confirm the phone number under Account Settings, then Security. Correct the country code, then request a new code. Codes expire after 10 minutes, so request a new one if the old one has expired.

## Ticket: Dashboard shows no data after login (resolved)
Symptom: The dashboard is blank, but the customer's orders are visible in Order History.
Cause: The browser was blocking the dashboard's data requests because of a privacy extension.
Resolution: Ask the customer to turn off ad blockers and privacy extensions for the site, or to try a private browsing window. Reloading the page after the change shows the data.

## Ticket: Customer cannot access shared team account (resolved)
Symptom: A team member sees "access denied" on the shared account page.
Cause: The account owner had removed the member from the team, which the member did not know.
Resolution: The account owner must invite the member again from Account Settings, then Team. The member accepts the new invitation by email.
