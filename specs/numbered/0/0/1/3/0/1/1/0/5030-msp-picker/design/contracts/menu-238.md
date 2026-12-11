# Menu 238 Contract

## CLI Input

Menu 238 exports license data for one MSP.

- When the session has multiple unique MSP grants, display one numbered item per MSP.
- Show the MSP name and role when those values exist.
- Select the only MSP directly and display its name.
- When the session has no valid MSP grants, ask for an MSP ID.
- For multiple choices, accept a number. Accept an exact MSP ID for the existing web portal.
- Return to the menu when the operator cancels or enters an invalid value.

## Mist Cloud Request

Use the existing `listMspLicenses` method with the current session and selected MSP ID. Do not add a request to discover MSPs.

## Export Result

Keep the existing summary and detail filenames. Keep the existing record keys and output backends.

Do not call the license method or write output after cancellation or invalid input.
