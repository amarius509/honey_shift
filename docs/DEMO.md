# HoneyShare — Scenariu Demo (Frontend / M3)

## 1. Pregătire înainte de demo
1. Verifică faptul că asset-urile Bootstrap sunt servite local din `frontend/static/` (`bootstrap.min.css`, `bootstrap.bundle.min.js`) — nu necesită acces la internet.
2. Pentru demo **offline / fără backend**, asigură-te că în `frontend/static/mock.js` flag-ul este setat la:
   ```js
   const USE_MOCK = true;