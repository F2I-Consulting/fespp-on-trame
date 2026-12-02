# fesviz-embed

The page that embeds FESVIZ (an iframe) talks to it by `postMessage`, with
the session documents of the API (`app/features/session_api`):

    { fesviz: "apply", document: {...} }   applies the document
    { fesviz: "state" }                     asks for the session as one

and hears back, from the iframe to its parent:

    { fesviz: "ready" }                     the page is mounted and listens
    { fesviz: "status", status: {...} }     the Session door's status, on change
    { fesviz: "state", state: {...} }       the document, on change

Only the origins the server lists (`FESPP_EMBED_ORIGINS`, "*" by default)
are heard; the answers go to the origin that spoke. No Python widget class:
the package only carries the bundle and its `module`.
