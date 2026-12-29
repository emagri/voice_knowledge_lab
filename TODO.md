# Roadmap

Completed milestones (all items below shipped):

- [x] Handle audio streams longer than one minute (chunking)
- [x] Keep a time index relative to the start of the file/stream
- [x] Identify the different voices in the stream, tracking who says what


Enhancements for the frontend:

1) in case the input file is an mp3, no file 00_audio.mp3 is generated. In this case the audio player in the Inspecting_*** tab should run the original mp3 file (or, if you prefer, it has to copy the original input file into 00_audio.mp3
2) in 'Launch a run', add a combo box with a parameter 'Diarization' and values On/Off: in case in the environment the extra diarization is available, set On as default, otherwise set Off and disable the combo box
3) in 'Launch a run', in case in the environment the extra tinyasr is available, set 'Transcription engine' to tinyasr as default, otherwise set it to faster-whisper and disable the combo box
4) in Run status, after Run is pressed, display:
	- the actual parameters set by the user
	- the actual command line to the CLI
	- the decisions made by the triage
	- a progress bar for all the steps running and still to complete; when a step is completed, the total time take by the step in minutes and seconds; when all is completed, the total time taken
Maybe for the point 4 some enhancements to the CLI will be necessary too


Open ideas:

- [ ] Build a concept map from transcribed and summarized content
  (`concept_map.py` / `hypertext.py` exist but are not wired into the CLI yet)
