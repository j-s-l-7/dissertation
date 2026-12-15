"""Company reports and documents: what companies file with regulators and exchanges.

    sec                SEC EDGAR bulk files: every filer, filing history and XBRL figures (US)
    sec_fsds           SEC Financial Statement Data Sets: face-statement figures to check companyfacts
    sec_insider        SEC Forms 3/4/5: insider transactions
    sec_13f            SEC Form 13F: institutional ownership
    sec_earnings_docs  US earnings releases (8-K Item 2.02 exhibits), full text
    sec_foreign_docs   non-US companies' 6-K reports filed with the SEC, full text
    esef               European and UK annual reports (ESEF xBRL-JSON), headline IFRS figures
    twse_xbrl          Taiwan quarterly financial reports (MOPS XBRL), every reported number
    india_docs         index of India's call transcripts, presentations and annual reports

Raw files live under data/raw/<source>/; tables under data/curated/equity/exchange/<ISO3>/.
"""
