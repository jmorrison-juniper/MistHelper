### Browser geocoding for menu 195

- **Changed**: If no browser mode is configured, use `--menu 195 --ui-geocode` to request browser geocoding. Interactive selection still uses automatic mode. (#5696)
- **Fixed**: A cached result without browser evidence no longer prevents a later browser lookup. The audit releases the browser after resolution or failure. (#5696, #5701)
