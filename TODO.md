FATTO - vedere come gestire flussi audio di lunghezza superiore a un minuto (bisognerà spezzettare in qualche modo il flusso audio)

- tenere traccia dei tempi: deve essere mantenuto un indice temporale con riferimento all'inizio del file audio (o dello streaming) 
- identificare le diverse voci presenti nel flusso audio, mantenendo l'indicazione di chi dice che cosa
- creare una mappa concettuale 

provare ad eseguire 
uv run voice-knowledge-lab data/samples/nopetsallowed_cummings_bt.mp3 --config config/pipeline.yaml
uv run voice-knowledge-lab data/samples/acidbath_garson_jf.mp3 --config config/pipeline.yaml
uv run voice-knowledge-lab data/samples/Il_brumale_Carduccian_Dannunziano.mp3 --config config/pipeline.yaml
uv run voice-knowledge-lab data/samples/Il_brumale_Carduccian_Dannunziano.mp3 --config config/pipeline.yaml --stream
