# Song recognition (beta)

Hear a song you like? Your phone recognises it with Shazam and sends it to Codetta:

- **In your library:** it goes in a playlist called **Shazamed**.
- **Not yet:** Codetta finds the album it's from on MusicBrainz. With Soulseek on (owner and library
  managers), the **whole album** is fetched, filed by the Inbox, and the song joins Shazamed once it's
  there. Without Soulseek, Codetta tells you which album it is.

Codetta never listens or recognises anything itself, and doesn't use any Shazam service: your phone
does the recognising, and Codetta only reads the title and artist it sends.

## iPhone: a Shortcut

iOS has Shazam built in, as the **Recognize Music** action in the Shortcuts app.

1. In Codetta, press **iPhone Shortcut** on the song recognition card at the top of Home (closed it? It's in
   Settings → Music apps). It has your
   address and app password, ready to copy, and the Shortcut.
2. Add **[Send to Codetta](https://www.icloud.com/shortcuts/3a26e2a80699449fa4cce9fd343248d4)** to your
   iPhone. It asks for those two things.
3. Put it on the **Action button**, in **Control Center**, or ask Siri to "Send to Codetta".

Your iPhone has to be able to reach your Codetta: on your home network, or wherever you open it from.
The app password is the one music apps use (music app access must be on). Each person has their own, and
a song sent with it goes in their own Shazamed.

### Or build it yourself

<img src="media/shortcut.webp" alt="The finished steps in Shortcuts" width="320">

1. In **Shortcuts**, tap **+** and add **Recognize Music**.
2. Add **Get Contents of URL**:
   - URL: `https://<your Codetta>/hooks/heard`
   - Method: **POST**
   - Headers: `Authorization` = `Bearer <your app password>`. The app password is the one music
     apps use: **Settings → Music apps** (music app access must be on). Each listener has their own,
     and a song sent with it goes in their own Shazamed.
   - Request Body: **JSON**, with `title` = the recognised song's **Title** and `artist` = its **Artist**.
3. Add **Get Dictionary Value** for the key `message`, then **Show Notification** with it: Codetta's
   answer ("“Come and See Me” is in your library: it's in Shazamed").
To send songs you found in the Shazam app before: turn on **Show in Share Sheet**, and send the
Shortcut's input as `text` instead of using Recognize Music.

## Android: Share → Codetta

1. Install Codetta on your phone: in Chrome, **⋮ → Install app** (or Add to Home screen).
2. In the **Shazam** app, open a song, tap **Share**, and pick **Codetta**.
3. Codetta opens, says what it did, and offers to play it when you have it.

## For other tools

`POST /hooks/heard` with `Authorization: Bearer <app password>` and a JSON body of either
`{"title": "…", "artist": "…"}` or `{"text": "…"}` (a share's text: "I used Shazam to discover Title by
Artist…", "Title by Artist" or "Artist - Title"). The answer is JSON: `status` (`have`, `fetching`,
`found`, `unknown` or `error`), a `message` to show, and `album` or `track` when there is one. A wrong
password gets 401; too many in a row from one address, 429 for a few minutes. The password is checked
before anything else in the request is read.
