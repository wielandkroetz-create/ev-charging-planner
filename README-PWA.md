# EV Charging Planner als PWA

## 1. Angular-PWA-Unterstützung installieren

Im Projektstamm ausführen:

```powershell
ng add @angular/pwa
```

Der Angular-CLI-Befehl installiert `@angular/service-worker`, aktiviert den Service-Worker-Build und erzeugt die Standard-PWA-Konfiguration.

## 2. Dateien übernehmen

- `public/manifest.webmanifest` nach `public/manifest.webmanifest`
- `public/icons/*` nach `public/icons/`
- `ngsw-config.json` in den Projektstamm
- `src/app/services/pwa-update.service.ts` nach `src/app/services/`
- Inhalte aus `index-head-snippet.html` in den `<head>` von `src/index.html`
- Provider aus `app.config.pwa-snippet.ts` in `src/app/app.config.ts` integrieren

## 3. Update-Service initialisieren

In `app.ts` injizieren:

```typescript
private readonly pwaUpdates = inject(PwaUpdateService);
```

Im Konstruktor einmal aufrufen:

```typescript
this.pwaUpdates.initialize();
```

## 4. Live-API bewusst nicht offline cachen

`ngsw-config.json` cached nur die App-Shell und statische Assets. Die externe Azure-/Energy-Charts-API wird nicht als Offline-Live-Datenquelle gecacht. Ohne Netzwerk soll die vorhandene GUI deshalb eine klare Nichtverfügbarkeitsmeldung anzeigen.

## 5. Produktions-Build testen

```powershell
ng build --configuration production
npx http-server -p 8080 -c-1 dist/ev-charging-planner/browser
```

Dann `http://localhost:8080` in einem privaten Browserfenster öffnen und unter DevTools > Application Manifest und Service Workers prüfen.

## 6. Installation

- Android/Chrome: Browsermenü > App installieren
- iPhone/Safari: Teilen > Zum Home-Bildschirm

Service Worker funktionieren in Produktion über HTTPS; localhost ist für lokale Tests zulässig.
