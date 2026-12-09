# JARVIS Mobile setup

1. **Install Tailscale on your PC.** Open `C:\Abhyudit_Files\JARVIS\thin_jarvis\mobile`, right-click `Install-Tailscale.ps1`, and choose **Run with PowerShell**. Approve the Windows prompt, then open Tailscale and sign in.

2. **Install Tailscale on your phone** from the Play Store. Sign in with the same account and connect it.

3. **Install JARVIS Mobile on your phone.** Copy `JARVIS-Mobile.apk` from the `mobile\dist` folder to your phone and open it. Allow installation when asked.

4. **Pair your phone.** Open **Pair JARVIS Mobile** on your PC desktop. Approve the Windows prompt. Copy the computer address and phone token into the phone app. Tap **Save pairing**, then **Test computer connection**. Keep the token private.

5. **Start voice control.** Connect your Raptor earbuds. Tap **Start hands-free listening** and allow the requested permissions. Say **Jarvis**, wait for **Yes?**, then ask **What time is it?** Repeat with the phone locked.

6. **Turn on caller announcements.** In the Phone app, open **Settings → Caller ID announcement → Announce caller ID → Only when using a headset**.

7. **Enable voice answering.** Install Google's **Voice Access** from the Play Store. Enable it under **Settings → Accessibility → Voice Access**, then turn on **Activate for incoming calls** in its settings. Test by saying **Answer call** when someone calls.

Keep your PC awake and online, and Tailscale connected on both devices. If listening stops when the phone locks, set JARVIS Mobile's battery use to **Unrestricted**. Test everything while stationary before riding. Tap **Stop** in the app or notification to stop listening.

**Next time:** Keep Tailscale connected, open JARVIS Mobile, and tap **Start hands-free listening**. You do not need to pair again after stopping listening or restarting your devices.
