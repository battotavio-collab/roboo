[app]
title = Robo Pavios M5
package.name = robopavios
package.domain = org.robo
source.dir = .
source.include_exts = py,png,jpg,json,pem
source.exclude_dirs = .github,bin,.buildozer,__pycache__,tests
version = 24.2

# iqoptionapi é copiada para dentro do projeto pelo workflow (pasta iqoptionapi/)
requirements = python3,kivy==2.3.0,requests==2.31.0,urllib3==1.26.18,idna,chardet,charset-normalizer,certifi,websocket-client==0.56.0,six,pytz,python-dateutil,simplejson

orientation = portrait
fullscreen = 0

android.permissions = INTERNET,WAKE_LOCK,ACCESS_NETWORK_STATE
android.api = 33
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.allow_backup = False

[buildozer]
log_level = 2
warn_on_root = 1
