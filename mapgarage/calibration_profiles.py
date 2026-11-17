"""Paires de référence identifiées par SHA-256 ; la preuve EPK est recalculée à la lecture."""

REFERENCE_PAIRS = (
    {
        "id": "psa-me744-p15tb0",
        "title": "Peugeot / Citroën · Bosch ME7.4.4 · P15Tb0",
        "firmware_id": "e56bf572983fc77e587d7748d3a34c99fedadd1d8b6e3e9aa7d29067c5f24aac",
        "definition_id": "fd785316b3df01e8416a3f253792da2496d0da7b8d59c86367b3d0a02502406a",
        "map_names": ["KFMIRL", "KFMIOP", "KFZW", "ABKKATTAB"],
    },
    {
        "id": "fiat-edc17c49-p1060",
        "title": "Fiat Freemont · Bosch EDC17C49 · P1060",
        "firmware_id": "074aa5614fc250c5987ceffcf16c7ce5fd5b8960084d87117aff7befa8379223",
        "definition_id": "1787fe9aa6584909479b204a318063622a3451e98c65c935221e1ff34e216008",
        "map_names": ["AccPed_trqEng_MAP", "AccPed_trqEngDrvAwy_MAP", "Conv_trqLdLvrPosNeutr_GCUR"],
    },
    {
        "id": "bentley-me1711-507810",
        "title": "Bentley Mulsanne · Bosch ME17.1.1 · 507810",
        "firmware_id": "30652d5acf5dc3cdc6fac0dead978cd8efe96c43bda7d11ebc7170694447bc32",
        "definition_id": "51b593fb74550f1706d6161e96ac26b1dc083de9a636c4db66f1f23aecfabb72",
        "map_names": ["KFMIOP", "MoF_trqEngAPP_0_MAP", "CoME_trqACLoad_CUR"],
    },
    {
        "id": "hyundai-genesis-691f200",
        "title": "Hyundai Genesis · 691F200",
        "firmware_id": "beac9d2eef8025a753bce37c48bc3e50cabc69734a81a673e6f442b0d6ca4881",
        "definition_id": "584dec2279d892cbb2f0d94b4454c086e03fcad8c92adb901734f602bdf94f90",
        "map_names": ["ip_tq_max_pvs_lim", "ip_fac_tq_req_driv_mon2"],
    },
    {
        "id": "jaguar-denso-b8n42",
        "title": "Jaguar · Denso · J_B8N42",
        "firmware_id": "470f6350aad75d3e98065d5cb39533f63c6c8c166ba083f0420308b09771da3b",
        "definition_id": "16b84f36edf545b86b3efbe73a4a0da61a9d01d28dbab6b9d8c418f73b30684f",
        "map_names": ["TCM_TRQEST_MAXLD_D", "MTH_PRGRS_DMDPRCTRQ_D"],
    },
    {
        "id": "maserati-me732-05km2",
        "title": "Maserati · Bosch ME7.3.2 · 05km2",
        "firmware_id": "e4bcd1d56987e28916917bc46bccbc44a0c5e7572c57368e4e0a42af0ecf3c30",
        "definition_id": "2fa9fba0a6b4c0bc4ca00f5b04def2aa6022accad785a74474e407f065117407",
        "map_names": ["KFMIOP", "KFPED", "KFMPED_UM"],
    },
)
