from uuid import UUID
import pytest
from fastapi import HTTPException
from pydantic import BaseModel
from backend.m9_applicant_listing import load_applicant_page

CLIENT=UUID('00000000-0000-4000-8000-000000000001')
JOB=UUID('00000000-0000-4000-8000-000000000002')
class Candidate(BaseModel):
    job_id: UUID
    screening_revision: int

def run(raw):
    calls=[]
    def cloud(*args,**kwargs):calls.append((args,kwargs));return raw
    result=load_applicant_page(cloud,Candidate,CLIENT,JOB,'fictional-token',1,25,0)
    assert calls[0][0]==('POST','/rest/v1/rpc/m9_list_job_applications','fictional-token')
    return result

def test_available_empty_is_distinct():
    assert run({'access':'available','applications':[],'has_more':False})=={'applications':[],'has_more':False}

def test_returns_validated_candidate():
    result=run({'access':'available','applications':[{'job_id':str(JOB),'screening_revision':1}],'has_more':True})
    assert result['applications'][0].job_id==JOB and result['has_more'] is True

@pytest.mark.parametrize('raw,status',[
    ({'access':'unavailable'},503),
    ({'access':'unavailable','applications':[]},502),
    ({'access':'available','applications':[],'has_more':1},502),
    ({'access':'available','applications':None,'has_more':False},502),
    ({'access':'available','applications':[{'job_id':str(CLIENT),'screening_revision':1}],'has_more':False},502),
    ({'access':'available','applications':[{'job_id':str(JOB),'screening_revision':2}],'has_more':False},502),
    ([],502),
])
def test_unavailable_or_bad_response_fails_closed(raw,status):
    with pytest.raises(HTTPException) as exc:run(raw)
    assert exc.value.status_code==status
