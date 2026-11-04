
var statisticsService = {
		search : function(searchType,page){
			var search = searchType
			var localArray = new Array();
			var localArrayLength = $('#localData > li').size();
			for(var i = 1; i < localArrayLength; i++) {
				if($($('#localData > li')[i]).hasClass('active')){
					localArray.push($($('#localData > li')[i]).data('local'));
				}
			}
			var allLocalCdYn ='N'
			if($($('#localData > li')[0]).hasClass('active')){
				allLocalCdYn ='Y'
			}
			var obj = new Object;
			obj.localCd = localArray;
			var searchYear =  $(".js-searchYear").val()
			var searchMonth = $(".js-searchMonth").val();
			var searchDate =  $(".js-searchYear").val() + $(".js-searchMonth").val();
			var periodStart = $('#periodStart').val() 
			var periodEnd = $('#periodEnd').val()
			var pageNum = page != undefined ? page : 1 ; 
			var json = {
					"pollutantType" : $('#pollutantType').val(),
					"searchYear" : searchYear,
					"searchMonth" : searchMonth,
					"searchDate" : searchDate,
					"pageNum" : pageNum,
					"periodStart" : periodStart,
					"periodEnd" : periodEnd,
					"localCd" : localArray,	//String으로 보내는데, 변경할 수 있음 변경하고 싶다
					"allLocalCdYn" : allLocalCdYn,	//String으로 보내는데, 변경할 수 있음 변경하고 싶다
			}
			
			if(searchType == 'hour' || searchType == 'hourLoc'){
				json['lGroup'] = $('#lGroup').val()
			}
			
			console.log(contextPath+'/statistics/period/'+search)
				
			if(searchType && (searchType === 'hour' || searchType === 'hourLoc')) {
				if(!periodStart){
					alert("시작일을 선택해주세요.")
					return;
				}
				
				if(!periodEnd){
					alert("종료일을 선택해주세요.")
					return;
				}
				
				var periodStartRepl = periodStart.replace(/-/gi, '');
				var periodEndRepl = periodEnd.replace(/-/gi, '');
				
				if(periodStartRepl.length != 8){
					alert("시작일 형식을 맞춰주세요. 예) 2020-01-01");
					return;
				}
				if(periodEndRepl.length != 8){
					alert("종료일 형식을 맞춰주세요. 예) 2020-01-01");
					return;
				}
				
				var periodStartDate = moment(periodStartRepl, 'YYYYMMDD');
				var periodEndDate = moment(periodEndRepl, 'YYYYMMDD');
				
				if(!periodStartDate.isValid()){
					alert("시작일이 유효한 날짜가 아닙니다.");
					return;
				}
				if(!periodEndDate.isValid()){
					alert("종료일이 유효한 날짜가 아닙니다.");
					return;
				}
				
				var dateDiff = periodEndDate.diff(periodStartDate, 'days');
				
				if(dateDiff < 0) {
					alert("종료일은 시작일 이후의 날짜여야 합니다.");
					return;
				} else if(searchType === 'hourLoc' && dateDiff > 31) {
					alert("시작일과 종료일의 차이가 31일 이내여야 합니다.");
					return;
				}
				else if(dateDiff > 62) {
					alert("시작일과 종료일의 차이가 62일 이내여야 합니다.");
					return;
				}
			}
			
			
			$.ajax({
				url: contextPath+'/statistics/period/'+search,
				method : "POST",
				data: JSON.stringify(json),
				contentType: 'application/json; charset=utf-8',
				success: function(result){
					var result = JSON.parse(result)
					var paging = result.paging;
					var array = result.list;
					//chart초기화
					if(myChart!="") myChart.destroy()
					switch (search) {
					case 'day':
						$('#day-table > tbody').empty();
						$('#day-table > tbody').append(drawTable.dayTable(array));
						chartService.dayPeriodChart(array)
						document.querySelector('.js-day-table-title').innerHTML = statisticsService.setMeasureDate(search)
						document.querySelector('.js-day-type').innerHTML = statisticsService.setPollutaltTypeName(search)
						break;
					case 'month':
						$('#month-table > tbody').empty();
						$('#month-table > tbody').append(drawTable.monthTable(array));
						chartService.monthPeriodChart(array)
						document.querySelector('.js-month-table-title').innerHTML = statisticsService.setMeasureDate(search)
						document.querySelector('.js-month-type').innerHTML = statisticsService.setPollutaltTypeName(search)
						break;
					case 'season':
						$('#season-table > tbody').empty();
						$('#season-table > tbody').append(drawTable.seasonTable(array));
						chartService.seasonPeriodChart(array)
						document.querySelector('.js-season-table-title').innerHTML = statisticsService.setMeasureDate(search)
						document.querySelector('.js-season-type').innerHTML = statisticsService.setPollutaltTypeName(search)
						break;
					case 'period':
						var totalAverage = result.totalAverage;
						$('#period-table > tbody').empty();
						$('#period-table > tbody').append(drawTable.periodTable(array,totalAverage));
						$('#pag').empty();
						$('#pag').append(paging);
						document.querySelector('.js-period-table-title').innerHTML = $('#periodStart').val() + ' ~ ' + $('#periodEnd').val()
						break;
					case 'hour':
						var LocList = result.LocList;
						var pollutNm = result.pollutantType;
						var lGroup = result.lGroup;
						$('#hour-table').empty();
						$('#hour-table').append(drawTable.hourTableTemplate(LocList,lGroup,periodStartDate,periodEndDate));
						$('#hour-table > tbody').empty();
						$('#hour-table > tbody').append(drawTable.hourTable(LocList,pollutNm,array));
						$('#pag').empty();
						$('#pag').append(paging);
						document.querySelector('.js-hour-type').innerHTML = statisticsService.setPollutaltTypeName(search)
						document.querySelector('.js-period-table-type').innerHTML = statisticsService.setPollutaltTypeName(search)
						document.querySelector('.js-period-table-title').innerHTML = periodStart + ' ~ ' + periodEnd
						break;
					case 'hourLoc':
						var LocList = result.LocList;
						var pollutNm = result.pollutantType;
						$('#hourLoc-table > tbody').empty();
						$('#hourLoc-table > tbody').append(drawTable.hourLocTable(array));
						$('#pag').empty();
						$('#pag').append(paging);
						document.querySelector('.js-period-table-title').innerHTML = periodStart + ' ~ ' + periodEnd;
						break;
					}
				}
			}) 
		},
		toggleLocalCd : function (obj) {
			var localCd = obj.data('local');
			var localNm = obj.data('name');
			var allBtnClickedYn = $($('#localData > li')[0]).hasClass('active')
			if(localCd == 'all') {
				if(allBtnClickedYn){
					$($('#localData > li > a')[0]).attr('title', '전체 선택됨');
					$(".tabListNm").html("전체");
				} else {
					obj.siblings().removeClass('active');
					obj.addClass('active')
					$($('#localData > li > a')[0]).attr('title', '전체 선택됨');
					$(".tabListNm").html("전체");
				}
			} else {
				if(obj.hasClass('active')){
					obj.removeClass('active');
					
					if(!allBtnClickedYn && $('#localData>li.active').length ==0){
						$($('#localData > li')[0]).addClass('active');
						$($('#localData > li > a')[0]).attr('title',  '전체 선택됨');
						$(".tabListNm").html("전체");
					}
				} else {
					if(allBtnClickedYn){
						$($('#localData > li')[0]).removeClass('active');
						$($('#localData > li > a')[0]).attr('title',  '전체');
					}
					
					obj.addClass('active');
				}
			}
		}
		
		, setPollutaltTypeName : function() {
			var type =$('#pollutantType').val();
			var txt = ''
			switch (type) {
			case 'pm10' :
				txt = '미세먼지 PM-10 (㎍/m<sup>3</sup>)'
				break;
			case 'pm25' :
				txt = '초미세먼지 PM-2.5 (㎍/m<sup>3</sup>)'
				break;
			case 'o3' :
				txt = '오존 O<sub>3</sub> (ppm)'
				break;
			case 'co' :
				txt = '일산화탄소 CO (ppm)'
				break;
			case 'no2' :
				txt = '이산화질소 NO<sub>2</sub> (ppm)'
				break;
			case 'so2' :
				txt = '아황산가스 SO<sub>2</sub> (ppm)'
				break;
			}
			return txt;
		}
		, setMeasureDate : function(periodType) {
			var type =$('#pollutantType').val();
			var txt = $('.js-searchYear').val() +'년 '
			var page = $('.sub-page.active').data('subpabe');
			if(periodType =='day') {
				txt+=  $('.js-searchMonth').val() +'월 ';
			}
			
			switch (type) {
			case 'pm10' :
				txt += ', 미세먼지 PM-10 (㎍/m<sup>3</sup>)'
				break;
			case 'pm25' :
				txt += ', 초미세먼지 PM-2.5 (㎍/m<sup>3</sup>)'
				break;
			case 'o3' :
				txt += ', 오존 O<sub>3</sub> (ppm)'
				break;
			case 'co' :
				txt += ', 일산화탄소 CO (ppm)'
				break;
			case 'no2' :
				txt += ', 이산화질소 NO<sub>2</sub> (ppm)'
				break;
			case 'so2' :
				txt += ', 아황산가스 SO<sub>2</sub> (ppm)'
				break;
			}
			return txt;
		}
		, excelDownload : function(type, url){
			var search = type
			var localArray = new Array();
			var localArrayLength = $('#localData > li').size();
			var url= contextPath+'/statistics/'+type+'Average/excel'
			var searchYear =  $(".js-searchYear").val()
			var searchMonth =  $(".js-searchMonth").val();
			var searchDate =  $(".js-searchYear").val() + $(".js-searchMonth").val();
			var periodStart = $('#periodStart').val() ;
			var periodEnd = $('#periodEnd').val();
			var allLocalCdYn ='N';
			var obj = new Object;
			
			if(type && (type === 'period' || type === 'hour' || type === 'hourLoc')) {
				
				if(!periodStart){
					alert("시작일을 선택해주세요.")
					return;
				}
				
				if(!periodEnd){
					alert("종료일을 선택해주세요.")
					return;
				}
				
				var periodStartRepl = periodStart.replace(/-/gi, '');
				var periodEndRepl = periodEnd.replace(/-/gi, '');
				
				if(periodStartRepl.length != 8){
					alert("시작일 형식을 맞춰주세요. 예) 2020-01-01");
					return;
				}
				if(periodEndRepl.length != 8){
					alert("종료일 형식을 맞춰주세요. 예) 2020-01-01");
					return;
				}
				
				var periodStartDate = moment(periodStartRepl, 'YYYYMMDD');
				var periodEndDate = moment(periodEndRepl, 'YYYYMMDD');
				
				if(!periodStartDate.isValid()){
					alert("시작일이 유효한 날짜가 아닙니다.");
					return;
				}
				if(!periodEndDate.isValid()){
					alert("종료일이 유효한 날짜가 아닙니다.");
					return;
				}
				
				var dateDiff = periodEndDate.diff(periodStartDate, 'days');
				
				if(dateDiff < 0) {
					alert("종료일은 시작일 이후의 날짜여야 합니다.");
					return;
				}
				else if(type === 'hourLoc' && dateDiff > 31) {
					alert("엑셀다운로드 기능은 시작일과 종료일의 차이가 31일 이내여야 합니다.");
					return;
				}
				else if(dateDiff > 62) {
					alert("엑셀다운로드 기능은 시작일과 종료일의 차이가 62일 이내여야 합니다.");
					return;
				}
			}
			
			for(var i = 1; i < localArrayLength; i++) {
				if($($('#localData > li')[i]).hasClass('active')){
					localArray.push($($('#localData > li')[i]).data('local'));
				}
			}
			
			obj.localCd = localArray;
			
			if($($('#localData > li')[0]).hasClass('active')){
				allLocalCdYn ='Y'
			}
			
			
			var json = {
					"pollutantType" : $('#pollutantType').val(),
					"searchYear" : searchYear,
					"searchMonth" : searchMonth,
					"searchDate" : searchDate,
					//"localCd" : localArray,	//String으로 보내는데, 변경할 수 있음 변경하고 싶다
					"periodStart" : periodStart,
					"periodEnd" : periodEnd,
					"allLocalCdYn" : allLocalCdYn	//String으로 보내는데, 변경할 수 있음 변경하고 싶다
			}
			
			if(type && (type === 'hour' || type === 'hourLoc')) {
				json['lGroup'] = $('#lGroup').val()
			}
			 
	        var inputs = '';
	        var param = replaceAll($.param(json),'%5B%5D','')
	        jQuery.each(param.split('&'), function(){
	            var pair = this.split('=');
	            inputs+='<input type="hidden" name="'+ pair[0] +'" value="'+ pair[1] +'" />';
	        });
	        for ( var i=0; i < localArray.length; i++ ) {
	        	inputs+='<input type="hidden" name="localCd" value="'+ localArray[i] +'" />';
	        }
	        // request를 보낸다.
	        jQuery('<form action="'+ url +'" method="'+ ('get'||'post') +'">'+inputs+'</form>')
	        .appendTo('body')
	        .submit()
	        .remove();
		}
	}
var htmlUtils = {
	encodeURI : function(contents, encoding) {
		var encoding = typeof encoding == 'undefined' || encoding == "" ? "UTF-8" : encoding;
		return encodeURIComponent(contents, encoding);
	},
	encodingCheck : function(contents) {
		var regCheck = /^[A-Za-z0-9]$/;
		return regCheck.test(contents);
	},
	tempQS : "",
	jsonToQS : function(param) {
		htmlUtils.tempQS = "";
		jsonToQSTemp(param);
		return htmlUtils.tempQS;
	}
}

function jsonToQSTemp(param, keyString) {
	if (typeof param == "object") {
		if (Array.isArray(param)) {
			for (var i = 0; i < param.length; i++) {
				if (typeof param[i] == "object") {
					jsonToQSTemp(param[i], keyString + "[" + i + "]");
				}
				else {
					if (typeof keyString != 'undefined' && keyString != "") {
						jsonToQSTemp(param[i], keyString + "[" + i + "]");
					}
				}
			}
		}
		else {
			for (var key in param) {
				if (typeof param[key] == "object") {
					if (Array.isArray(param[key])) {
						jsonToQSTemp(param[key], key);	
					}
					else {
						jsonToQSTemp(param[key]);	
					}
				}
				else {
					if (typeof keyString != 'undefined' && keyString != "") {
						jsonToQSTemp(param[key], keyString + "." + key);
					}
					else {
						jsonToQSTemp(param[key], key);
					}
				}
			}
		}
	}
	else {
		if (htmlUtils.tempQS != "") {
			htmlUtils.tempQS += "&"
		}
		if (!htmlUtils.encodingCheck(param)) {
			param = htmlUtils.encodeURI(param);
		}
		htmlUtils.tempQS += keyString + "=" + param;
	}
}
function replaceAll(str, searchStr, replaceStr) {
	  return str.split(searchStr).join(replaceStr);
}