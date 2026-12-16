# Audio Translator

Live interpretation of one spoken source into translated speech for an audience, in the style of a conference interpreter.

## Language

**Speaker**:
The person whose live speech is the input to be translated.
_Avoid_: Presenter, talker, source

**Listener**:
A person in the audience who receives the translated speech.
_Avoid_: User, attendee, consumer

**Source Language**:
The language the Speaker is currently speaking.
_Avoid_: Input language, from-language

**Target Language**:
A language into which the Speaker's speech is translated for Listeners.
_Avoid_: Output language, to-language

**Session**:
One continuous live event being interpreted, from start to stop, with its configured Source and Target Languages. Several Speakers may take turns within a Session.
_Avoid_: Event, stream, run

**Operator**:
The person who sets up, starts, monitors and stops a Session.
_Avoid_: Admin, technician

**Language Channel**:
The continuous translated output of a Session in one Target Language, which Listeners tune into and which can be routed to a venue audio output.
_Avoid_: Stream, track, output

**Termbase**:
A per-Session list of names and specialist terms with their required renderings in each language, loaded by the Operator.
_Avoid_: Glossary, dictionary, vocabulary list

**Segment**:
A clause or sentence of the Speaker's speech that is translated and spoken as one unit; once spoken it is never retracted.
_Avoid_: Chunk, utterance, sentence

**Lag**:
For one Segment on one Language Channel: the time from the Speaker starting the Segment to Listeners starting to hear its translation.
_Avoid_: Latency (when meaning this end-to-end delay), delay

**Passthrough**:
Fallback in which Listeners hear the Speaker's original audio, at reduced volume, because the translation of their Target Language is unavailable.
_Avoid_: Bypass, raw audio
