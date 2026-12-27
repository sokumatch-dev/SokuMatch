import sys
if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":
        from sokurank.server_smoke import smoke
        smoke(sys.argv[2])
    else:
        from sokurank.server_gui import main
        main()
