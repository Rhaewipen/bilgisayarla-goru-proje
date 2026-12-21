@echo off
cd /d "%~dp0"
if not exist node_modules (
  echo Ilk calistirma: paketler kuruluyor, birkac dakika surebilir...
  call npm install
)
echo Telefonda Expo Go ile asagidaki QR kodunu okut. Kapatmak icin Ctrl+C.
call npx expo start
pause
