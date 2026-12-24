import pytest

import test_short_c
import verify_governor_profile as profile


def valid_report():
    return ("INIT,uart_ready,115200\n" +
            test_short_c.report().replace(
                f"STAGE8C170,mixed_softfp,{test_short_c.MANIFEST['build_identity']},170000000,115200",
                "STAGE8C160,mixed_softfp,governor_profile_160_v1,160000000,115200",
            ).replace(
                "END,0,3000",
                "P,0,5080,10160,30000,1000,2000,300,100000,100,90000,50000,30000,2000\n"
                "P,1,920,28520,85000,1000,2000,300,100000,100,90000,50000,30000,2000\n"
                "P,2,0,0,0,0,0,0,0,0,0,0,0,0\nEND,0,3000",
            ))


def test_profile_report_and_invalid_counts():
    result = profile.verify_profile(valid_report(), test_short_c.REFERENCE, test_short_c.TOLERANCES)
    assert not result["failures"]
    modified = valid_report().replace("P,1,920,28520", "P,1,920,28519")
    assert profile.verify_profile(modified, test_short_c.REFERENCE, test_short_c.TOLERANCES)["failures"]


def test_missing_profile_row_is_rejected():
    with pytest.raises(ValueError):
        profile.verify_profile(valid_report().replace("P,2,", "Q,2,", 1),
                               test_short_c.REFERENCE, test_short_c.TOLERANCES)
