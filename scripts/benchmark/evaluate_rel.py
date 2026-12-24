import numpy as np  # noqa
ALIASES = {"Joseph_Blatter": "Sepp_Blatter", "Choi_Sung-hong": "Sung_Hong_Choi", "John_Gruden": "Jon_Gruden", "Nan_Wang": "Wang_Nan",
           "Mireya_Elisa_Moscoso_Rodriguez": "Mireya_Moscoso", "Wang_Yingfan": "Yingfan_Wang", "Hasan_Wirayuda": "Hassan_Wirajuda",
           "Ruano_Pascual": "Virgina_Ruano_Pascal", "Noer_Moeis": "Noer_Muis", "Chyung_Dai-chul": "Dai_Chul_Chyung",
           "Doc_Rivers": "Glenn_Rivers", "Bill_Pryor": "William_Pryor_Jr", "Talisa_Bratt": "Talisa_Soto", "Felipe_De_Borbon": "Prince_Felipe",
           "Cristina_Fernandez": "Cristina_Kirchner", "Odai_Hussein": "Uday_Hussein", "Stephan_Eberharter": "Stephen_Ebberharter"}
MOTHER_CHILD = [("Hillary_Clinton", "Chelsea_Clinton"), ("Queen_Elizabeth_II", "Prince_Charles"),
                ("Queen_Elizabeth_II", "Princess_Anne"), ("Goldie_Hawn", "Kate_Hudson"),
                ("Blythe_Danner", "Gwyneth_Paltrow"), ("Janet_Leigh", "Jamie_Lee_Curtis"),
                ("Priscilla_Presley", "Lisa_Marie_Presley"), ("Tippi_Hedren", "Melanie_Griffith"),
                ("Grace_Kelly", "Princess_Caroline"), ("Grace_Kelly", "Princess_Stephanie"),
                ("Queen_Sofia", "Prince_Felipe"), ("Queen_Sofia", "Infanta_Cristina")]
FATHER_CHILD = [("George_HW_Bush", "George_W_Bush"), ("George_HW_Bush", "Jeb_Bush"), ("Bill_Clinton", "Chelsea_Clinton"),
                ("Prince_Charles", "Prince_William"), ("Prince_Charles", "Prince_Harry"), ("Kirk_Douglas", "Michael_Douglas"),
                ("Martin_Sheen", "Charlie_Sheen"), ("Jon_Voight", "Angelina_Jolie"), ("Tony_Curtis", "Jamie_Lee_Curtis"),
                ("Saddam_Hussein", "Uday_Hussein"), ("Saddam_Hussein", "Qusai_Hussein"), ("Peter_Fonda", "Bridget_Fonda")]
SIBLINGS = [("George_W_Bush", "Jeb_Bush"), ("Prince_William", "Prince_Harry"), ("Prince_Charles", "Princess_Anne"),
            ("Uday_Hussein", "Qusai_Hussein"), ("Venus_Williams", "Serena_Williams"), ("Ralf_Schumacher", "Michael_Schumacher"),
            ("Vanessa_Redgrave", "Lynn_Redgrave"), ("Jane_Fonda", "Peter_Fonda"),
            ("Princess_Caroline", "Princess_Stephanie"), ("Prince_Felipe", "Infanta_Cristina"),
            ("Caroline_Kennedy", "John_F_Kennedy_Jr")]
TWINS = [("Mary-Kate_Olsen", "Ashley_Olsen"), ("Tamara_Mowry", "Tia_Mowry"), ("James_Phelps", "Oliver_Phelps")]
