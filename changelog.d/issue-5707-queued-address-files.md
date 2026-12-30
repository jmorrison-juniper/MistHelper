### Menu 195 file selection

- **Fixed**: If a selected file disappears, the portal stops the audit instead of selecting another file or repeating the prompt (#5707).
  If no file exists, the portal asks for an address file before it accepts the run (#5713).
- **Security**: The portal stops before Mist access if a selected file becomes unreadable. The readers omit file names and rejected fields from logs (#5715).
